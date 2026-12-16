"""Cohere Transcribe routing: silence, fallback, hash, cancel, and the old whisper model."""
from __future__ import annotations

import io
import os
import sys
import tempfile
import threading
import time
import unittest
import wave
from array import array
from pathlib import Path
from unittest.mock import patch

from ipta_win import info, models, transcribe
from ipta_win.app import AppState
from ipta_win.cohere_engine import (
    CHUNK_SECONDS,
    SPEECH_RMS_FLOOR,
    CohereEngine,
    _sum_squares_pcm16le,
    plan_chunk_bounds,
    speech_present,
)


def write_wav(path: Path, samples: list[int], rate: int = 16000) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(array("h", samples).tobytes())


class SpeechGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_silence_is_empty_and_does_not_start_the_server(self):
        wav = self.root / "silence.wav"
        write_wav(wav, [0] * 16000 * 3)
        self.assertFalse(speech_present(wav))
        started = []

        def argv(port, key):
            started.append((port, key))
            return [sys.executable, "-c", "import time; time.sleep(30)"]

        engine = CohereEngine(Path(sys.executable), self.root / "text.gguf", self.root / "audio.gguf", argv_fn=argv)
        self.addCleanup(engine.cancel)
        self.assertEqual(engine.transcribe(wav), "")
        self.assertEqual(engine.last_reason, "no-speech")
        self.assertEqual(started, [])

    def test_quiet_bench_floor_keeps_audible_samples(self):
        wav = self.root / "tone.wav"
        write_wav(wav, [40] * 1600)
        self.assertGreaterEqual(40, SPEECH_RMS_FLOOR)
        self.assertTrue(speech_present(wav))
        quiet = self.root / "below.wav"
        write_wav(quiet, [10] * 1600)
        self.assertFalse(speech_present(quiet))

    def test_rms_reads_little_endian_samples(self):
        raw = (40).to_bytes(2, "little", signed=True) * 4
        total, count = _sum_squares_pcm16le(raw)
        self.assertEqual((count, total), (4, 40 * 40 * 4))
        wav = self.root / "le.wav"
        payload = (40).to_bytes(2, "little", signed=True) * 160
        with wave.open(str(wav), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(payload)
        self.assertTrue(speech_present(wav))
        source = Path(speech_present.__code__.co_filename).read_text(encoding="utf-8")
        self.assertIn("byteswap", source)
        self.assertIn('sys.byteorder != "little"', source)

    def test_audioop_is_not_imported(self):
        source = Path(speech_present.__code__.co_filename).read_text(encoding="utf-8")
        self.assertNotIn("audioop", source)

    def test_chunks_cover_the_file_and_cut_on_the_quiet_tail(self):
        rate = 16000
        samples = array("h", [8000] * (rate * 50))
        quiet_at = int(28.0 * rate)
        quiet_end = int(28.2 * rate)
        for index in range(quiet_at, quiet_end):
            samples[index] = 0
        bounds = plan_chunk_bounds(samples, rate)
        self.assertGreaterEqual(len(bounds), 2)
        cursor = 0
        for start, end in bounds:
            self.assertEqual(start, cursor)
            self.assertGreater(end, start)
            self.assertLessEqual(end - start, int(CHUNK_SECONDS * rate))
            cursor = end
        self.assertEqual(cursor, len(samples))
        cut = bounds[0][1]
        self.assertGreaterEqual(cut, quiet_at)
        self.assertLessEqual(cut, quiet_end)


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.old = os.environ.get("IPTA_SUPPORT_DIR")
        os.environ["IPTA_SUPPORT_DIR"] = str(self.root / "support")
        self.addCleanup(self.restore_support)
        self.logs: list[str] = []
        self.addCleanup(patch.stopall)

    def restore_support(self):
        if self.old is None:
            os.environ.pop("IPTA_SUPPORT_DIR", None)
        else:
            os.environ["IPTA_SUPPORT_DIR"] = self.old

    def loud(self) -> Path:
        path = self.root / "loud.wav"
        write_wav(path, [8000] * 1600)
        return path

    def test_server_start_failure_uses_whisper_once(self):
        engine = CohereEngine(
            Path(sys.executable), self.root / "text.gguf", self.root / "audio.gguf",
            argv_fn=lambda port, key: [sys.executable, "-c", "import sys; sys.exit(3)"],
        )
        self.addCleanup(engine.cancel)
        with patch.object(transcribe, "_cohere_engine", return_value=engine), \
                patch.object(transcribe, "_raw_transcribe", return_value="위스퍼") as raw, \
                patch.object(info, "log", side_effect=self.logs.append):
            self.assertEqual(transcribe.transcribe(self.loud()), "위스퍼")
        raw.assert_called_once()
        self.assertTrue(any(line == "engine=whisper reason=start-failed" for line in self.logs))
        self.assertFalse(any("위스퍼" in line for line in self.logs))

    def test_old_whisper_model_still_transcribes(self):
        whisper = info.model_path()
        whisper.parent.mkdir(parents=True, exist_ok=True)
        whisper.write_bytes(b"legacy-whisper")
        with patch.object(transcribe, "_raw_transcribe", return_value="옛 모델") as raw, \
                patch.object(info, "log", side_effect=self.logs.append):
            self.assertEqual(transcribe.transcribe(self.loud()), "옛 모델")
        raw.assert_called_once()
        self.assertIn("engine=whisper reason=cohere-model-missing", self.logs)
        self.assertEqual(whisper.read_bytes(), b"legacy-whisper")

    def test_cohere_failure_without_whisper_file_does_not_ask_for_a_download(self):
        text = info.cohere_text_path()
        audio = info.cohere_audio_path()
        text.parent.mkdir(parents=True, exist_ok=True)
        text.write_bytes(b"cohere-text")
        audio.write_bytes(b"cohere-audio")
        self.assertFalse(info.model_path().exists())
        engine = CohereEngine(
            Path(sys.executable), text, audio,
            argv_fn=lambda port, key: [sys.executable, "-c", "import sys; sys.exit(3)"],
        )
        self.addCleanup(engine.cancel)
        with patch.object(transcribe, "_cohere_engine", return_value=engine), \
                patch.object(transcribe, "_raw_transcribe", side_effect=AssertionError("whisper fallback")), \
                patch.object(info, "log", side_effect=self.logs.append):
            with self.assertRaises(RuntimeError) as caught:
                transcribe.transcribe(self.loud())
        self.assertEqual(str(caught.exception), "받아 적지 못했습니다. 다시 말해 주세요.")
        self.assertNotIn("모델을 받으세요", str(caught.exception))
        self.assertTrue(any(line == "engine=whisper reason=start-failed" for line in self.logs))
        self.assertTrue(any("whisper-model-missing" in line for line in self.logs))

    def test_cancel_stops_the_request_and_does_not_fall_back(self):
        flag = self.root / "posted"
        script = self.root / "slow_server.py"
        script.write_text(
            "import sys, time\n"
            "from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer\n"
            "port = flag = None\n"
            "args = sys.argv[1:]\n"
            "i = 0\n"
            "while i < len(args):\n"
            "    if args[i] == '--port':\n"
            "        port = int(args[i+1]); i += 2\n"
            "    elif args[i] == '--flag':\n"
            "        flag = args[i+1]; i += 2\n"
            "    else:\n"
            "        i += 1\n"
            "class H(BaseHTTPRequestHandler):\n"
            "    def do_GET(self):\n"
            "        self.send_response(200); self.end_headers(); self.wfile.write(b'ok')\n"
            "    def do_POST(self):\n"
            "        n = int(self.headers.get('Content-Length', '0') or 0)\n"
            "        if n: self.rfile.read(n)\n"
            "        if flag: open(flag, 'w').close()\n"
            "        time.sleep(30)\n"
            "        body = b'{\"text\":\"late\"}'\n"
            "        self.send_response(200)\n"
            "        self.send_header('Content-Length', str(len(body)))\n"
            "        self.end_headers(); self.wfile.write(body)\n"
            "    def log_message(self, *args):\n"
            "        return\n"
            "ThreadingHTTPServer(('127.0.0.1', port), H).serve_forever()\n",
            encoding="utf-8",
        )
        engine = CohereEngine(
            Path(sys.executable), self.root / "text.gguf", self.root / "audio.gguf", timeout=30,
            argv_fn=lambda port, key: [sys.executable, str(script), "--port", str(port), "--flag", str(flag)],
        )
        self.addCleanup(engine.cancel)
        errors = []
        previous = transcribe._cohere
        transcribe._cohere = engine
        self.addCleanup(lambda: setattr(transcribe, "_cohere", previous))

        def work():
            try:
                transcribe.transcribe(self.loud())
            except RuntimeError as exc:
                errors.append(str(exc))

        with patch.object(transcribe, "_cohere_engine", return_value=engine), \
                patch.object(transcribe, "_raw_transcribe", side_effect=AssertionError("whisper fallback")):
            thread = threading.Thread(target=work)
            thread.start()
            deadline = time.monotonic() + 5
            while not flag.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(flag.exists())
            transcribe.cancel()
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, ["받아쓰기를 취소했습니다"])
        self.assertTrue(engine._proc is None or engine._proc.poll() is not None)

    def test_default_argv_is_loopback_and_uses_a_fresh_key_slot(self):
        engine = CohereEngine(Path("llama-server.exe"), Path("text.gguf"), Path("audio.gguf"))
        self.addCleanup(engine.cancel)
        argv = engine.argv(18977, "local-test-key")
        self.assertEqual(argv[argv.index("--host") + 1], "127.0.0.1")
        self.assertEqual(argv[argv.index("--api-key") + 1], "local-test-key")
        self.assertIn("--no-webui", argv)
        self.assertNotIn("0.0.0.0", " ".join(argv))


class CohereDownloadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old = os.environ.get("IPTA_SUPPORT_DIR")
        os.environ["IPTA_SUPPORT_DIR"] = str(Path(self.tmp.name) / "support")
        self.addCleanup(self.restore_support)
        self.text = b"cohere-text"
        self.audio = b"cohere-audio"
        self.addCleanup(patch.stopall)
        patch.object(info, "COHERE_TEXT_BYTES", len(self.text)).start()
        patch.object(info, "COHERE_AUDIO_BYTES", len(self.audio)).start()
        patch.object(info, "COHERE_TEXT_SHA256", __import__("hashlib").sha256(self.text).hexdigest()).start()
        patch.object(info, "COHERE_AUDIO_SHA256", __import__("hashlib").sha256(self.audio).hexdigest()).start()

    def restore_support(self):
        if self.old is None:
            os.environ.pop("IPTA_SUPPORT_DIR", None)
        else:
            os.environ["IPTA_SUPPORT_DIR"] = self.old

    def opener(self, audio: bytes):
        def open_url(req, **kwargs):
            if req.full_url == info.COHERE_TEXT_URL:
                return io.BytesIO(self.text)
            if req.full_url == info.COHERE_AUDIO_URL:
                return io.BytesIO(audio)
            raise AssertionError(req.full_url)
        return open_url

    def test_bad_sha_is_rejected_and_whisper_file_stays(self):
        whisper = info.model_path()
        whisper.parent.mkdir(parents=True, exist_ok=True)
        whisper.write_bytes(b"keep-whisper")
        err = models.download(opener=self.opener(b"x" * len(self.audio)))
        self.assertIn("손상", err)
        self.assertEqual(info.cohere_text_path().read_bytes(), self.text)
        self.assertFalse(info.cohere_audio_path().exists())
        self.assertEqual(whisper.read_bytes(), b"keep-whisper")
        self.assertFalse(info.cohere_audio_path().with_suffix(".part").exists())

    def test_verified_pair_skips_network(self):
        self.assertIsNone(models.download(opener=self.opener(self.audio)))
        self.assertIsNone(models.download(opener=lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("network"))))

    def test_whisper_user_can_keep_dictating_while_the_new_model_downloads(self):
        state = AppState()
        state.model_ready = True
        with patch.object(models, "whisper_size_ready", return_value=True), \
                patch.object(models, "cohere_size_ready", return_value=False), \
                patch("ipta_win.app.threading.Thread") as thread:
            state.download_model()
            self.assertEqual(state.phase, "idle")
            self.assertTrue(state.download_active)
            state.download_model()
            self.assertEqual(thread.call_count, 1)


CHUNK_SERVER = r"""
import io, os, sys, wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

port = out_dir = None
fail_seq = 0
args = sys.argv[1:]
i = 0
while i < len(args):
    if args[i] == "--port":
        port = int(args[i + 1]); i += 2
    elif args[i] == "--dir":
        out_dir = args[i + 1]; i += 2
    elif args[i] == "--fail-seq":
        fail_seq = int(args[i + 1]); i += 2
    else:
        i += 1
seq = 0

def wav_bytes(body):
    start = body.find(b"RIFF")
    if start < 0 or start + 8 > len(body):
        return b""
    size = int.from_bytes(body[start + 4:start + 8], "little")
    end = start + 8 + size
    return body[start:end] if end <= len(body) else body[start:]

class H(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def do_POST(self):
        global seq
        n = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(n) if n else b""
        blob = wav_bytes(body)
        frames = 0
        rate = 1
        dur = 0.0
        if blob:
            with wave.open(io.BytesIO(blob), "rb") as audio:
                frames = audio.getnframes()
                rate = audio.getframerate() or 1
                dur = frames / float(rate)
        seq += 1
        this = seq
        too_long = dur > 35.0
        failed = too_long or (fail_seq and this == fail_seq)
        status = 400 if failed else 200
        with open(os.path.join(out_dir, "%04d.wav" % this), "wb") as handle:
            handle.write(blob)
        with open(os.path.join(out_dir, "requests.log"), "a", encoding="utf-8") as handle:
            handle.write("%d %d %.6f %d\n" % (this, frames, dur, status))
            handle.flush()
            os.fsync(handle.fileno())
        if failed:
            message = "takes a single media chunk, the audio may be too long" if too_long else "chunk failed"
            payload = ('{"error":{"message":"%s"}}' % message).encode()
        else:
            payload = ('{"text":"%d"}' % this).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args):
        return

ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
"""


class LongChunkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.old = os.environ.get("IPTA_SUPPORT_DIR")
        os.environ["IPTA_SUPPORT_DIR"] = str(self.root / "support")
        self.addCleanup(self.restore_support)
        self.script = self.root / "chunk_server.py"
        self.script.write_text(CHUNK_SERVER, encoding="utf-8")
        self.rate = 16000

    def restore_support(self):
        if self.old is None:
            os.environ.pop("IPTA_SUPPORT_DIR", None)
        else:
            os.environ["IPTA_SUPPORT_DIR"] = self.old

    def engine(self, out: Path, fail_seq: int = 0) -> CohereEngine:
        def argv(port, _key):
            command = [sys.executable, str(self.script), "--port", str(port), "--dir", str(out)]
            if fail_seq:
                command += ["--fail-seq", str(fail_seq)]
            return command

        engine = CohereEngine(
            Path(sys.executable), self.root / "text.gguf", self.root / "audio.gguf",
            timeout=20, argv_fn=argv,
        )
        self.addCleanup(engine.cancel)
        return engine

    def rows(self, out: Path) -> list[list[str]]:
        return [line.split() for line in (out / "requests.log").read_text(encoding="utf-8").splitlines() if line.strip()]

    def posted_frames(self, out: Path) -> bytes:
        blob = b""
        for path in sorted(out.glob("*.wav")):
            with wave.open(str(path), "rb") as audio:
                self.assertLessEqual(audio.getnframes() / audio.getframerate(), 34.0)
                self.assertLessEqual(audio.getnframes(), int(CHUNK_SECONDS * self.rate))
                blob += audio.readframes(audio.getnframes())
        return blob

    def test_over_35s_is_several_ordered_requests_at_most_34s(self):
        seconds = 100
        self.assertGreater(seconds, 35)
        wav = self.root / "long.wav"
        write_wav(wav, [8000] * (self.rate * seconds), self.rate)
        out = self.root / "posts"
        out.mkdir()
        before = set(Path(tempfile.gettempdir()).glob("ipta-cohere-*"))
        text = self.engine(out).transcribe(wav)
        after = set(Path(tempfile.gettempdir()).glob("ipta-cohere-*"))
        self.assertEqual(before, after)
        got = self.rows(out)
        self.assertGreaterEqual(len(got), 2)
        self.assertTrue(all(row[3] == "200" for row in got))
        self.assertTrue(all(float(row[2]) <= 34.0 for row in got))
        with wave.open(str(wav), "rb") as audio:
            original = audio.readframes(audio.getnframes())
            self.assertEqual(audio.getnframes(), self.rate * seconds)
        posted = self.posted_frames(out)
        self.assertEqual(len(posted), len(original))
        self.assertEqual(posted, original)
        seqs = [int(row[0]) for row in got]
        self.assertEqual(seqs, list(range(1, len(seqs) + 1)))
        self.assertEqual(text, " ".join(str(number) for number in seqs))

    def test_silent_middle_piece_is_not_sent(self):
        samples: list[int] = []
        for seconds, amp in ((25, 8000), (40, 0), (35, 8000)):
            samples.extend([amp] * (self.rate * seconds))
        wav = self.root / "gap.wav"
        write_wav(wav, samples, self.rate)
        bounds = plan_chunk_bounds(array("h", samples), self.rate)
        speech: list[tuple[int, int]] = []
        silent: list[tuple[int, int]] = []
        for index, (start, end) in enumerate(bounds):
            piece = self.root / f"plan-{index}.wav"
            write_wav(piece, samples[start:end], self.rate)
            if speech_present(piece):
                speech.append((start, end))
            else:
                silent.append((start, end))
        self.assertGreaterEqual(len(silent), 1)
        self.assertGreaterEqual(len(speech), 1)
        out = self.root / "posts"
        out.mkdir()
        self.engine(out).transcribe(wav)
        with wave.open(str(wav), "rb") as audio:
            raw = audio.readframes(audio.getnframes())
        expected = b"".join(raw[start * 2:end * 2] for start, end in speech)
        posted = self.posted_frames(out)
        self.assertEqual(posted, expected)
        self.assertLess(len(posted), len(raw))
        posted_parts = []
        for path in sorted(out.glob("*.wav")):
            with wave.open(str(path), "rb") as audio:
                posted_parts.append(audio.readframes(audio.getnframes()))
        for start, end in silent:
            self.assertNotIn(raw[start * 2:end * 2], posted_parts)
        self.assertEqual(len(self.rows(out)), len(speech))

    def test_cancel_between_chunks_does_not_send_the_rest(self):
        wav = self.root / "cancel.wav"
        write_wav(wav, [8000] * (self.rate * 80), self.rate)
        out = self.root / "posts"
        out.mkdir()
        engine = self.engine(out)
        calls = {"n": 0}
        original = engine._post

        def wrapped(path, timeout):
            calls["n"] += 1
            text = original(path, timeout)
            if calls["n"] == 1:
                engine._cancel = True
            return text

        engine._post = wrapped
        with patch.object(transcribe, "_cohere_engine", return_value=engine), \
                patch.object(transcribe, "_raw_transcribe", side_effect=AssertionError("whisper fallback")):
            with self.assertRaises(RuntimeError) as caught:
                transcribe.transcribe(wav)
        self.assertEqual(str(caught.exception), "받아쓰기를 취소했습니다")
        self.assertEqual(calls["n"], 1)
        self.assertEqual(len(self.rows(out)), 1)

    def test_one_failed_chunk_uses_whisper_once_for_the_whole_file(self):
        wav = self.root / "fail.wav"
        write_wav(wav, [8000] * (self.rate * 100), self.rate)
        out = self.root / "posts"
        out.mkdir()
        engine = self.engine(out, fail_seq=2)
        logs: list[str] = []
        with patch.object(transcribe, "_cohere_engine", return_value=engine), \
                patch.object(transcribe, "_raw_transcribe", return_value="위스퍼") as raw, \
                patch.object(info, "log", side_effect=logs.append):
            self.assertEqual(transcribe.transcribe(wav), "위스퍼")
        raw.assert_called_once()
        self.assertEqual(raw.call_args.args[0], wav)
        got = self.rows(out)
        self.assertEqual([row[0] for row in got], ["1", "2"])
        self.assertEqual(got[0][3], "200")
        self.assertEqual(got[1][3], "400")
        self.assertTrue(any(line == "engine=whisper reason=http-error" for line in logs))
        self.assertFalse(any("위스퍼" in line for line in logs))


class DownloadStatusTests(unittest.TestCase):
    def test_idle_success_replaces_the_stuck_integrity_line(self):
        state = AppState(status_line="버튼을 누르면 받아 적습니다")
        with patch.object(models, "whisper_size_ready", return_value=True), \
                patch.object(models, "cohere_size_ready", return_value=False), \
                patch("ipta_win.app.threading.Thread") as thread, \
                patch.object(transcribe, "prepare"):
            state.download_model()
            self.assertEqual(state.phase, "idle")

            def complete(on_progress):
                on_progress(10, 10)
                self.assertEqual(state.status_line, "버튼을 누르면 받아 적습니다")
                return None

            with patch.object(models, "download", side_effect=complete):
                thread.call_args.kwargs["target"]()
        self.assertEqual(state.phase, "idle")
        self.assertEqual(state.status_line, "준비 완료 · 녹음 버튼을 누르세요")
        self.assertTrue(state.model_ready)

    def test_progress_does_not_cover_the_listening_line(self):
        state = AppState()
        with patch.object(models, "whisper_size_ready", return_value=True), \
                patch.object(models, "cohere_size_ready", return_value=False), \
                patch("ipta_win.app.threading.Thread") as thread, \
                patch.object(transcribe, "prepare"):
            state.download_model()
            state.phase = "recording"
            state.status_line = "듣는 중"

            def complete(on_progress):
                on_progress(10, 10)
                self.assertEqual(state.status_line, "듣는 중")
                return None

            with patch.object(models, "download", side_effect=complete):
                thread.call_args.kwargs["target"]()
        self.assertEqual(state.phase, "recording")
        self.assertEqual(state.status_line, "듣는 중")


class PinTests(unittest.TestCase):
    def test_pinned_digests_and_separated_llama_helpers(self):
        self.assertEqual(info.COHERE_TEXT_BYTES, 89_563_136)
        self.assertEqual(info.COHERE_AUDIO_BYTES, 383_457_888)
        self.assertEqual(info.COHERE_BYTES, 473_021_024)
        self.assertEqual(info.COHERE_TEXT_SHA256, "27564359d217fecf66bbc587108004176dadd4d0bfd7b7bde99013da72caba03")
        self.assertEqual(info.COHERE_AUDIO_SHA256, "d62d82cb2613505342c83d78e0fee9d4b63aaad858f7c6d71a899e1e1f94c569")
        script = Path(__file__).resolve().parents[1] / "scripts" / "build_windows.ps1"
        text = script.read_text(encoding="utf-8")
        self.assertIn("63ccde3d7ab97c0d8e9dfcead4d800dfe32d4fdd23c761b6d66bf1f04f44ad7d", text)
        self.assertIn("Helpers/llama", text)
        self.assertIn("llama-server.exe must stay inside Helpers/llama", text)
        self.assertIn("& $LlamaExe --version", text)
        self.assertIn("llama-server.exe --version failed", text)


if __name__ == "__main__":
    unittest.main()
