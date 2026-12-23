from __future__ import annotations

import os
import shutil
from pathlib import Path

PRODUCT_KO = "입타"
PRODUCT_EN = "Ipta"
LABEL = "입타"
MAX_SECONDS = 600.0
MODEL_NAME = "ggml-small.bin"
MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin"
MODEL_SHA256 = "1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b"
MODEL_BYTES = 487_601_967
WHISPER_CLI_NAME = "whisper-cli.exe"
COHERE_REVISION = "5f9f904d20e6f5184dbf8458400d4782dc272b58"
COHERE_TEXT_NAME = "cohere-transcribe-2.0-nano-Q8_0.gguf"
COHERE_TEXT_URL = (
    "https://huggingface.co/ggml-org/cohere-transcribe-2.0-nano-GGUF/resolve/"
    + COHERE_REVISION
    + "/cohere-transcribe-2.0-nano-Q8_0.gguf"
)
COHERE_TEXT_SHA256 = "27564359d217fecf66bbc587108004176dadd4d0bfd7b7bde99013da72caba03"
COHERE_TEXT_BYTES = 89_563_136
COHERE_AUDIO_NAME = "mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf"
COHERE_AUDIO_URL = (
    "https://huggingface.co/ggml-org/cohere-transcribe-2.0-nano-GGUF/resolve/"
    + COHERE_REVISION
    + "/mmproj-cohere-transcribe-2.0-nano-Q8_0.gguf"
)
COHERE_AUDIO_SHA256 = "d62d82cb2613505342c83d78e0fee9d4b63aaad858f7c6d71a899e1e1f94c569"
COHERE_AUDIO_BYTES = 383_457_888
COHERE_BYTES = COHERE_TEXT_BYTES + COHERE_AUDIO_BYTES
MODEL_SIZE_SHORT = "약 451 MiB"
MODEL_SIZE_LONG = "약 451 MiB(473,021,024바이트, 약 473 MB)"
NEED_MODEL_NOTE = (
    "첫 사용에는 인터넷으로 모델 약 451 MiB를 받아야 합니다. "
    "준비 후에는 오프라인으로 받아 적을 수 있습니다."
)
DOWNLOAD_BUTTON = "지금 받기 · 약 451 MiB"
DOWNLOAD_CONNECT_NOTE = "서버에 연결하는 중 · 약 451 MiB · 인터넷 연결이 필요합니다"
DOWNLOAD_KEEP_NOTE = "새 모델을 받는 중 · 약 451 MiB · 그동안 기존 모델로 받아 적습니다"
WHISPER_READY_NOTE = "기존 모델로 받아 적을 수 있습니다. 새 모델 약 451 MiB를 받는 동안에도 말할 수 있습니다."
READY_NOTE = "준비됐어요. 말해도 됩니다."
OFFLINE_READY_NOTE = "준비됐어요. 인터넷 없이 받아 적을 수 있습니다."


def host_allowed(host: str) -> bool:
    h = (host or "").lower()
    if h == "huggingface.co" or h.endswith(".huggingface.co"):
        return True
    if h.endswith(".cdn.hf.co") or h.endswith(".xethub.hf.co"):
        return True
    return False


def url_allowed(url: str) -> bool:
    from urllib.parse import urlparse

    parsed = urlparse(url)
    return parsed.scheme == "https" and host_allowed(parsed.hostname or "")


def support_dir() -> Path:
    override = os.environ.get("IPTA_SUPPORT_DIR") or os.environ.get("MALGYEOL_SUPPORT_DIR")
    if override:
        path = Path(override)
    else:
        base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
        path = Path(base) / "Ipta"
    path.mkdir(parents=True, exist_ok=True)
    return path


def models_dir() -> Path:
    path = support_dir() / "Models"
    path.mkdir(parents=True, exist_ok=True)
    return path


def model_path() -> Path:
    return models_dir() / MODEL_NAME


def cohere_text_path() -> Path:
    return models_dir() / COHERE_TEXT_NAME


def cohere_audio_path() -> Path:
    return models_dir() / COHERE_AUDIO_NAME


def helpers_dir() -> Path:
    path = support_dir() / "Helpers"
    path.mkdir(parents=True, exist_ok=True)
    return path


def icon_path() -> Path:
    bundled = Path(__file__).resolve().parents[1] / "ipta.ico"
    if bundled.is_file():
        return bundled
    return support_dir() / "ipta.ico"


def export_notices() -> Path:
    """고지 글을 지원 폴더에 풀어 놓는다. EXE 가 푼 임시 폴더는 앱을 끄면 사라진다."""
    here = Path(__file__).resolve()
    source = here.parents[1]  # EXE 안. 소스에서 실행하면 저장소 맨 위에 있다.
    if not (source / "THIRD_PARTY_NOTICES.md").is_file():
        source = here.parents[2]
    target = support_dir() / "OpenSourceNotices"
    shutil.copytree(source / "licenses", target / "licenses", dirs_exist_ok=True)
    shutil.copyfile(source / "LICENSE", target / "LICENSE.txt")
    notice = target / "THIRD_PARTY_NOTICES.txt"
    shutil.copyfile(source / "THIRD_PARTY_NOTICES.md", notice)
    return notice


def log_path() -> Path:
    return support_dir() / "ipta.log"


def settings_path() -> Path:
    return support_dir() / "settings.json"


def keys_dir() -> Path:
    path = support_dir() / "keys"
    path.mkdir(parents=True, exist_ok=True)
    return path


def log(message: str) -> None:
    from datetime import datetime, timezone

    line = f"{datetime.now(timezone.utc).isoformat()} {message}\n"
    path = log_path()
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line)
