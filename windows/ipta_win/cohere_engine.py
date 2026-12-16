"""Local Cohere Transcribe 2 Nano server. Same calls as WarmEngine: prepare, transcribe, cancel."""
from __future__ import annotations

import array
import atexit
import http.client
import json
import math
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import wave
from pathlib import Path

from .winhide import hidden_kwargs

# whisper-cli --vad still loads ggml-small and took 6.18s for one second of audio
# (fleurs-0131, -d 1000, bench whisper-cli + Roaming ggml-small, 2026-12-16).
# ipta-transcriber loads that same acoustic model before silero. Both add more than
# one second, so silence is rejected by PCM energy before the server starts.
# Floor 15 sits under the quietest of 200 bench clips (RMS 31.4) and above digital silence.
SPEECH_RMS_FLOOR = 15.0
# llama-server b13355 returns 200 through 34s and 400 from 36s ("audio may be too long").
# Pieces stay at or under 30s. The cut is the quietest 20ms window in the last 10s.
CHUNK_SECONDS = 30.0
CUT_TAIL_SECONDS = 10.0
QUIET_WINDOW_SECONDS = 0.02
_JOB_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_CREATE_SUSPENDED = 0x00000004


class CohereError(RuntimeError):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _sum_squares_pcm16le(raw: bytes) -> tuple[int, int]:
    """Sum of squares for little-endian signed 16-bit PCM. WAV stores that byte order."""
    count = len(raw) // 2
    if count <= 0:
        return 0, 0
    samples = array.array("h")
    samples.frombytes(raw[: count * 2])
    if sys.byteorder != "little":
        samples.byteswap()
    total = 0
    for sample in samples:
        value = int(sample)
        total += value * value
    return total, count


def speech_present(wav: Path) -> bool:
    """True when the clip is loud enough to transcribe. Unreadable audio is left to the caller."""
    try:
        with wave.open(str(wav), "rb") as audio:
            if audio.getsampwidth() != 2 or audio.getnframes() <= 0:
                return True
            total = 0
            count = 0
            pending = audio.getnframes()
            window = max(1, audio.getframerate() or 16000)
            while pending > 0:
                raw = audio.readframes(min(window, pending))
                pending -= min(window, pending)
                squares, got = _sum_squares_pcm16le(raw)
                if got <= 0:
                    continue
                count += got
                total += squares
                if math.sqrt(total / count) >= SPEECH_RMS_FLOOR:
                    return True
    except (OSError, EOFError, wave.Error):
        return True
    if count == 0:
        return False
    return math.sqrt(total / count) >= SPEECH_RMS_FLOOR


def _frame_levels(frames: bytes, nframes: int, sampwidth: int, nchannels: int) -> array.array | None:
    if sampwidth != 2 or nframes <= 0 or nchannels <= 0:
        return None
    width = nchannels * 2
    raw = frames[: nframes * width]
    if len(raw) < nframes * width:
        return None
    samples = array.array("h")
    samples.frombytes(raw)
    if sys.byteorder != "little":
        samples.byteswap()
    if nchannels == 1:
        return samples
    mono = array.array("h")
    for frame in range(nframes):
        base = frame * nchannels
        acc = 0
        for channel in range(nchannels):
            acc += int(samples[base + channel])
        mono.append(int(acc / nchannels))
    return mono


def _quietest_cut(samples: array.array, search_start: int, search_end: int, rate: int) -> int:
    """Latest start of the quietest short window inside [search_start, search_end)."""
    window = max(1, int(QUIET_WINDOW_SECONDS * rate))
    if search_end - search_start <= 1:
        return max(search_start, search_end - 1)
    last_start = search_end - window
    if last_start < search_start:
        last_start = search_start
    hop = max(1, window // 2)
    best_at = search_start
    best_score: int | None = None
    pos = search_start
    while pos <= last_start:
        end = min(search_end, pos + window)
        score = 0
        for index in range(pos, end):
            value = int(samples[index])
            score += value * value
        if best_score is None or score <= best_score:
            best_score = score
            best_at = pos
        if pos == last_start:
            break
        pos = min(last_start, pos + hop)
    return best_at


def plan_chunk_bounds(samples: array.array, rate: int) -> list[tuple[int, int]]:
    """Cover every sample once. Each piece is at most 30 seconds."""
    count = len(samples)
    if count <= 0:
        return []
    if rate <= 0:
        return [(0, count)]
    limit = int(CHUNK_SECONDS * rate)
    tail = int(CUT_TAIL_SECONDS * rate)
    if limit < 1 or count <= limit:
        return [(0, count)]
    if tail < 1 or tail >= limit:
        tail = max(1, limit // 3)
    bounds = [0]
    pos = 0
    while count - pos > limit:
        window_end = pos + limit
        search_start = max(pos + 1, window_end - tail)
        cut = _quietest_cut(samples, search_start, window_end, rate)
        if cut <= pos or cut > window_end:
            cut = window_end
        bounds.append(cut)
        pos = cut
    bounds.append(count)
    return list(zip(bounds, bounds[1:]))


def _hard_bounds(nframes: int, rate: int) -> list[tuple[int, int]]:
    if nframes <= 0:
        return []
    limit = int(CHUNK_SECONDS * rate) if rate > 0 else nframes
    if limit < 1 or nframes <= limit:
        return [(0, nframes)]
    bounds: list[tuple[int, int]] = []
    pos = 0
    while pos < nframes:
        end = min(nframes, pos + limit)
        bounds.append((pos, end))
        pos = end
    return bounds


def _join_transcripts(parts: list[str]) -> str:
    return " ".join(part.strip() for part in parts if part.strip())


def _write_chunk(path: Path, nchannels: int, sampwidth: int, rate: int, payload: bytes) -> None:
    with wave.open(str(path), "wb") as out:
        out.setnchannels(nchannels)
        out.setsampwidth(sampwidth)
        out.setframerate(rate)
        out.writeframes(payload)


def _bind_kill_on_close(proc: subprocess.Popen) -> int | None:
    """Windows Job Object: the server dies when this handle closes, including a hard kill of 입타."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class BasicLimit(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class IoCounters(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class ExtendedLimit(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimit),
            ("IoInfo", IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    kernel32.CreateJobObjectW.restype = ctypes.c_void_p
    kernel32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.SetInformationJobObject.restype = wintypes.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    kernel32.CloseHandle.restype = wintypes.BOOL
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        return None
    info = ExtendedLimit()
    info.BasicLimitInformation.LimitFlags = _JOB_LIMIT_KILL_ON_JOB_CLOSE
    if not kernel32.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
        kernel32.CloseHandle(job)
        return None
    handle = getattr(proc, "_handle", None)
    if not handle or not kernel32.AssignProcessToJobObject(job, int(handle)):
        kernel32.CloseHandle(job)
        return None
    return int(job)


def _resume_suspended(proc: subprocess.Popen) -> None:
    import ctypes
    from ctypes import wintypes

    ntdll = ctypes.WinDLL("ntdll")
    ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
    ntdll.NtResumeProcess.restype = ctypes.c_long
    status = ntdll.NtResumeProcess(int(proc._handle))
    if status < 0:
        try:
            proc.kill()
        except OSError:
            pass
        raise CohereError("start-failed")


def _multipart(wav: Path, payload: bytes) -> tuple[str, bytes]:
    boundary = "ipta" + secrets.token_hex(16)
    fields = [("language", "ko"), ("response_format", "json")]
    chunks: list[bytes] = []
    for name, value in fields:
        chunks.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode()
        )
    chunks.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"audio.wav\"\r\n"
        f"Content-Type: audio/wav\r\n\r\n".encode()
        + payload
        + b"\r\n"
    )
    chunks.append(f"--{boundary}--\r\n".encode())
    return boundary, b"".join(chunks)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class CohereEngine:
    def __init__(self, binary: Path, text_model: Path, audio_model: Path, timeout: float = 60.0,
                 idle_timeout: float = 90.0, argv_fn=None):
        self.binary = binary
        self.text_model = text_model
        self.audio_model = audio_model
        self.timeout = timeout
        self.idle_timeout = idle_timeout
        self._argv_fn = argv_fn
        self.last_reason = "ok"
        self.last_chunks = 0
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._conn: http.client.HTTPConnection | None = None
        self._job: int | None = None
        self._port = 0
        self._api_key = ""
        self._cancel = False
        self._idle: threading.Timer | None = None
        self._idle_generation = 0
        atexit.register(self.cancel)

    def argv(self, port: int, api_key: str) -> list[str]:
        if self._argv_fn:
            return list(self._argv_fn(port, api_key))
        return [
            str(self.binary),
            "-m", str(self.text_model),
            "--mmproj", str(self.audio_model),
            "--host", "127.0.0.1",
            "--port", str(port),
            "--no-webui",
            "-t", "4",
            "--api-key", api_key,
        ]

    def _close_conn(self) -> None:
        conn, self._conn = self._conn, None
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass

    def _close_job(self) -> None:
        job, self._job = self._job, None
        if not job or sys.platform != "win32":
            return
        import ctypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        kernel32.CloseHandle(job)

    def _stop(self) -> None:
        self._idle_generation += 1
        if self._idle:
            self._idle.cancel()
            self._idle = None
        self._close_conn()
        proc, self._proc = self._proc, None
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        if proc is not None:
            try:
                proc.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                pass
        self._close_job()
        self._api_key = ""

    def cancel(self) -> None:
        self._cancel = True
        self._close_conn()
        proc = self._proc
        if proc is not None and proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        with self._lock:
            self._stop()

    def _arm_idle(self) -> None:
        if self._idle:
            self._idle.cancel()
        self._idle_generation += 1
        self._idle = threading.Timer(self.idle_timeout, self._expire, args=(self._idle_generation,))
        self._idle.daemon = True
        self._idle.start()

    def _expire(self, generation: int) -> None:
        with self._lock:
            if generation == self._idle_generation:
                self._stop()

    def _health(self) -> bool:
        req_headers = {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}
        conn = http.client.HTTPConnection("127.0.0.1", self._port, timeout=0.5)
        try:
            conn.request("GET", "/health", headers=req_headers)
            resp = conn.getresponse()
            resp.read(256)
            return resp.status == 200
        finally:
            conn.close()

    def _ready(self) -> None:
        if self._cancel:
            raise CohereError("cancelled")
        if self._proc is not None and self._proc.poll() is None:
            return
        self._stop()
        port = _free_port()
        api_key = secrets.token_urlsafe(24)
        argv = self.argv(port, api_key)
        extra: dict[str, object] = {}
        if sys.platform == "win32":
            extra["creationflags"] = _CREATE_SUSPENDED
        try:
            proc = subprocess.Popen(
                argv,
                cwd=str(self.binary.parent if self.binary.parent else Path(".")),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **hidden_kwargs(extra),
            )
        except OSError as exc:
            raise CohereError("start-failed") from exc
        self._proc = proc
        self._port = port
        self._api_key = api_key
        if self._cancel:
            raise CohereError("cancelled")
        if sys.platform == "win32":
            self._job = _bind_kill_on_close(proc)
            _resume_suspended(proc)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if self._cancel:
                raise CohereError("cancelled")
            if proc.poll() is not None:
                raise CohereError("start-failed")
            try:
                if self._health():
                    return
            except (OSError, http.client.HTTPException, TimeoutError):
                pass
            time.sleep(0.2)
        raise CohereError("health-failed")

    def prepare(self) -> None:
        with self._lock:
            self._cancel = False
            try:
                self._ready()
                self._arm_idle()
            except (OSError, RuntimeError):
                self._stop()

    def _post(self, wav: Path, timeout: float) -> str:
        payload = wav.read_bytes()
        boundary, body = _multipart(wav, payload)
        conn = http.client.HTTPConnection("127.0.0.1", self._port, timeout=timeout)
        self._conn = conn
        done = threading.Event()

        def watch() -> None:
            while not done.wait(0.2):
                if self._cancel:
                    self._close_conn()
                    return

        threading.Thread(target=watch, daemon=True).start()
        try:
            conn.request(
                "POST",
                "/v1/audio/transcriptions",
                body=body,
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": f"multipart/form-data; boundary={boundary}",
                    "Content-Length": str(len(body)),
                },
            )
            resp = conn.getresponse()
            data = resp.read(1_000_001)
        except (TimeoutError, socket.timeout):
            if self._cancel:
                raise CohereError("cancelled")
            raise CohereError("timeout")
        except (OSError, http.client.HTTPException):
            if self._cancel:
                raise CohereError("cancelled")
            raise CohereError("http-error")
        finally:
            done.set()
            self._close_conn()
        if self._cancel:
            raise CohereError("cancelled")
        if resp.status != 200 or len(data) > 1_000_000:
            raise CohereError("http-error" if resp.status != 200 else "bad-response")
        try:
            parsed = json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise CohereError("bad-response")
        text = parsed.get("text") if isinstance(parsed, dict) else None
        if not isinstance(text, str):
            raise CohereError("bad-response")
        return text.strip()

    def _no_speech(self) -> str:
        self.last_chunks = 0
        self.last_reason = "no-speech"
        self._arm_idle()
        return ""

    def _pieces(self, wav: Path) -> tuple[list[tuple[Path, int]], tempfile.TemporaryDirectory[str] | None]:
        """Speech pieces in order. Silent pieces are omitted. One short file keeps its own path."""
        try:
            with wave.open(str(wav), "rb") as audio:
                nchannels = audio.getnchannels()
                sampwidth = audio.getsampwidth()
                rate = audio.getframerate() or 0
                nframes = audio.getnframes()
                frames = audio.readframes(nframes)
        except wave.Error:
            if not speech_present(wav):
                return [], None
            return [(wav, 0)], None
        levels = _frame_levels(frames, nframes, sampwidth, nchannels)
        bounds = plan_chunk_bounds(levels, rate) if levels is not None else _hard_bounds(nframes, rate)
        if not bounds or sampwidth <= 0 or nchannels <= 0:
            if not speech_present(wav):
                return [], None
            return [(wav, nframes)], None
        if len(bounds) == 1 and bounds[0] == (0, nframes):
            if not speech_present(wav):
                return [], None
            return [(wav, nframes)], None
        folder = tempfile.TemporaryDirectory(prefix="ipta-cohere-")
        root = Path(folder.name)
        frame_width = sampwidth * nchannels
        pieces: list[tuple[Path, int]] = []
        try:
            for index, (start, end) in enumerate(bounds):
                if self._cancel:
                    raise CohereError("cancelled")
                payload = frames[start * frame_width : end * frame_width]
                path = root / f"{index}.wav"
                _write_chunk(path, nchannels, sampwidth, rate, payload)
                if not speech_present(path):
                    continue
                pieces.append((path, end - start))
        except Exception:
            folder.cleanup()
            raise
        if not pieces:
            folder.cleanup()
            return [], None
        return pieces, folder

    def transcribe(self, wav: Path, timeout: float | None = None) -> str:
        budget = self.timeout if timeout is None else timeout
        with self._lock:
            if self._idle:
                self._idle.cancel()
            self._idle_generation += 1
            self._cancel = False
            self.last_chunks = 0
            folder: tempfile.TemporaryDirectory[str] | None = None
            try:
                pieces, folder = self._pieces(wav)
                if not pieces:
                    return self._no_speech()
                self._ready()
                parts: list[str] = []
                for path, _count in pieces:
                    if self._cancel:
                        raise CohereError("cancelled")
                    parts.append(self._post(path, budget))
                    self.last_chunks += 1
                self.last_reason = "ok"
                self._arm_idle()
                return _join_transcripts(parts)
            except CohereError:
                self._stop()
                raise
            except (OSError, wave.Error) as exc:
                self._stop()
                raise CohereError("cohere-failed") from exc
            finally:
                if folder is not None:
                    folder.cleanup()
