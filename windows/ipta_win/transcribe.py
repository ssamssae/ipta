from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import wave
from pathlib import Path

from . import info
from .winhide import hidden_kwargs

VAD_MODEL_NAME = "ggml-silero-v5.1.2.bin"


def vad_model_path(binary: Path) -> Path:
    model = binary.with_name(VAD_MODEL_NAME)
    if not model.is_file():
        raise RuntimeError("말소리 확인 파일이 없습니다. 입타를 다시 설치하세요.")
    return model


def vad_cli_args(binary: Path) -> list[str]:
    return ["--vad", "--vad-model", str(vad_model_path(binary)),
            "--vad-min-speech-duration-ms", "100"]


def request_timeout(wav: Path, minimum: float = 90.0) -> float:
    """Allow long recordings to finish on CPU without extending short-job deadlines."""
    try:
        with wave.open(str(wav), "rb") as audio:
            seconds = audio.getnframes() / audio.getframerate()
        return max(minimum, min(1200.0, seconds * 2 + 30))
    except (OSError, EOFError, wave.Error, ZeroDivisionError):
        return minimum


def whisper_cli(bundle_dir: Path | None = None) -> Path | None:
    names = ("whisper-cli.exe", "whisper-cli") if sys.platform != "win32" else ("whisper-cli.exe",)
    candidates: list[Path] = []
    if bundle_dir:
        candidates.extend(bundle_dir / name for name in names)
    bundled = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])) / "Helpers"
    candidates.extend(bundled / name for name in names)
    candidates.extend(info.helpers_dir() / name for name in names)
    here = Path(sys.executable).resolve().parent
    candidates.extend(here / name for name in names)
    for path in candidates:
        if path.is_file():
            return path
    return None


def _cli_transcribe(wav: Path, model: Path | None = None, cli: Path | None = None) -> str:
    binary = cli or whisper_cli()
    if binary is None:
        raise RuntimeError("앱 안의 whisper-cli 를 찾지 못했습니다. 다시 설치하세요.")
    model_file = model or info.model_path()
    if not model_file.is_file():
        raise RuntimeError("모델 파일이 없습니다. 창에서 모델을 받으세요.")
    # A fresh output path prevents an empty result from reusing an earlier transcript.
    with tempfile.TemporaryDirectory(prefix="ipta-transcribe-") as folder:
        out_base = Path(folder) / "result"
        proc = subprocess.run(
            [str(binary), "-m", str(model_file), "-f", str(wav), "-l", "ko",
             "-nt", "-np", "-otxt", "-of", str(out_base), "-t", "4",
             *vad_cli_args(binary)],
            timeout=request_timeout(wav), capture_output=True, check=False,
            cwd=str(binary.parent), env={**os.environ, "HOME": str(Path.home())},
            **hidden_kwargs(),
        )
        stdout = (proc.stdout or b"").decode("utf-8", errors="replace")
        stderr = (proc.stderr or b"").decode("utf-8", errors="replace")
        if proc.returncode != 0:
            raise RuntimeError(f"whisper-cli 종료 {proc.returncode}: {stderr[-400:]}")
        txt = Path(str(out_base) + ".txt")
        if txt.is_file():
            return txt.read_text(encoding="utf-8", errors="replace").strip()
        return stdout.strip()


_engine = None
_engine_key = None
_cohere = None
_cohere_key = None
_generation = 0
_pool_lock = threading.Lock()
_SAFE_REASONS = {
    "start-failed",
    "health-failed",
    "http-error",
    "bad-response",
    "timeout",
    "cancelled",
    "cohere-failed",
    "cohere-model-missing",
    "cohere-binary-missing",
    "cohere-unavailable",
    "no-speech",
}


def llama_server() -> Path | None:
    name = "llama-server.exe"
    roots: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass) / "Helpers" / "llama")
    roots.append(Path(__file__).resolve().parents[1] / "Helpers" / "llama")
    roots.append(info.helpers_dir() / "llama")
    exe_dir = Path(sys.executable).resolve().parent
    roots.append(exe_dir / "Helpers" / "llama")
    roots.append(exe_dir / "llama")
    for root in roots:
        path = root / name
        if path.is_file():
            return path
    return None


def _cohere_block_reason() -> str:
    try:
        ready = info.cohere_text_path().is_file() and info.cohere_audio_path().is_file()
    except OSError:
        return "cohere-model-missing"
    if not ready:
        return "cohere-model-missing"
    if llama_server() is None:
        return "cohere-binary-missing"
    return "cohere-unavailable"


def _cohere_engine():
    from .cohere_engine import CohereEngine
    global _cohere, _cohere_key
    binary = llama_server()
    try:
        text, audio = info.cohere_text_path(), info.cohere_audio_path()
    except OSError:
        return None
    if binary is None or not text.is_file() or not audio.is_file():
        return None
    key = (str(binary), str(text), text.stat().st_mtime_ns, str(audio), audio.stat().st_mtime_ns)
    with _pool_lock:
        if key != _cohere_key:
            if _cohere:
                _cohere.cancel()
            _cohere, _cohere_key = CohereEngine(binary, text, audio), key
        return _cohere


def _get_engine(model: Path, binary: Path):
    from .warm_engine import WarmEngine
    global _engine, _engine_key
    worker = binary.with_name("ipta-transcriber.exe" if sys.platform == "win32" else "ipta-transcriber")
    if not worker.is_file(): return None
    vad = vad_model_path(binary)
    key = (str(worker), str(model), model.stat().st_mtime_ns, str(vad), vad.stat().st_mtime_ns)
    with _pool_lock:
        if key != _engine_key:
            if _engine: _engine.cancel()
            _engine, _engine_key = WarmEngine(worker, model, vad_model=vad), key
        return _engine


def prepare() -> None:
    def work():
        try:
            engine = _cohere_engine()
            if engine is not None:
                engine.prepare()
                return
            binary, model = whisper_cli(), info.model_path()
            if binary and model.is_file():
                warmed = _get_engine(model, binary)
                if warmed:
                    warmed.prepare()
        except (OSError, RuntimeError):
            pass
    threading.Thread(target=work, daemon=True).start()


def cancel() -> None:
    global _generation
    _generation += 1
    if _cohere:
        _cohere.cancel()
    if _engine:
        _engine.cancel()


def _cohere_files_ready() -> bool:
    try:
        return info.cohere_text_path().is_file() and info.cohere_audio_path().is_file()
    except OSError:
        return False


def _fallback_transcribe(wav: Path, reason: str) -> str:
    """One whisper pass. A present Cohere model with no whisper file is a failed take, not a missing download."""
    info.log(f"engine=whisper reason={reason}")
    try:
        whisper_ready = info.model_path().is_file()
    except OSError:
        whisper_ready = False
    if _cohere_files_ready() and not whisper_ready:
        info.log(f"engine=whisper reason={reason} whisper-model-missing")
        raise RuntimeError("받아 적지 못했습니다. 다시 말해 주세요.")
    return _raw_transcribe(wav, None, None)


def transcribe(wav: Path, model: Path | None = None, cli: Path | None = None) -> str:
    if model is not None or cli is not None:
        return _raw_transcribe(wav, model, cli)
    generation = _generation
    engine = _cohere_engine()
    if engine is None:
        return _fallback_transcribe(wav, _cohere_block_reason())
    from .cohere_engine import CohereError
    try:
        text = engine.transcribe(wav, timeout=request_timeout(wav, engine.timeout))
    except CohereError as exc:
        if exc.reason == "cancelled" or generation != _generation:
            raise RuntimeError("받아쓰기를 취소했습니다") from exc
        reason = exc.reason if exc.reason in _SAFE_REASONS else "cohere-failed"
        return _fallback_transcribe(wav, reason)
    if generation != _generation:
        raise RuntimeError("받아쓰기를 취소했습니다")
    if engine.last_reason == "no-speech":
        info.log("engine=cohere reason=no-speech")
    else:
        info.log("engine=cohere")
    return text


def _raw_transcribe(wav: Path, model: Path | None = None, cli: Path | None = None) -> str:
    generation = _generation
    model_file, binary = model or info.model_path(), cli or whisper_cli()
    if binary and model_file.is_file():
        try:
            engine = _get_engine(model_file, binary)
            if engine: return engine.transcribe(wav, timeout=request_timeout(wav, engine.timeout))
        except (OSError, RuntimeError):
            if generation != _generation: raise RuntimeError("받아쓰기를 취소했습니다")
    return _cli_transcribe(wav, model_file, binary)
