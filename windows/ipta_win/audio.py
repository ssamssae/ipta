from __future__ import annotations

import re
import sys
import threading
import wave
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from . import info

NO_MIC = (
    "마이크가 꺼져 있거나 기본 입력이 없습니다. "
    "윈도우 설정에서 소리 → 입력으로 가서 마이크를 켜고 기본으로 지정하세요."
)


DEFAULT_ID = "default"       # 「윈도 기본 마이크」를 고른 설정. 번호 자리에 적는다.
MME_NAME_MAX = 31            # MME 는 이름을 여기서 자른다


class Mic(NamedTuple):
    """소리 방식 하나에 나온 마이크 한 줄. 같은 마이크가 방식마다 한 번씩 나온다."""
    id: str
    name: str
    api: str = ""
    default: bool = False    # 그 방식에서 윈도 기본 마이크
    alias: bool = False      # 「사운드 매퍼」처럼 윈도 기본을 가리키는 이름뿐인 줄


class Choice(NamedTuple):
    """고르는 칸의 한 줄. 방식마다 나온 같은 마이크를 하나로 묶었다."""
    label: str
    name: str
    mics: list[Mic]          # 입타가 열기 좋은 차례(MME, DirectSound, WASAPI). WASAPI 는 16kHz 를 거절한다.


_guard = threading.RLock()   # 목록을 다시 읽는 일과 녹음을 여는 일이 겹치지 않게 한다
_seen: tuple | None = None   # PortAudio 가 목록을 읽을 때 윈도에 꽂혀 있던 것
_streams = 0


def _plugged_inputs() -> tuple:
    """윈도에 지금 꽂힌 입력 기기의 기본 번호와 이름들. 1~2ms 라 녹음할 때마다 봐도 된다."""
    import ctypes
    from ctypes import wintypes

    class Caps(ctypes.Structure):
        _pack_ = 1
        _fields_ = [("maker", wintypes.WORD), ("product", wintypes.WORD), ("version", wintypes.UINT), ("name", wintypes.WCHAR * 32),
                    ("formats", wintypes.DWORD), ("channels", wintypes.WORD), ("reserved", wintypes.WORD)]

    winmm = ctypes.WinDLL("winmm")
    winmm.waveInGetDevCapsW.argtypes = [ctypes.c_size_t, ctypes.POINTER(Caps), wintypes.UINT]
    winmm.waveInMessage.argtypes = [ctypes.c_void_p, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p]
    preferred, flags, caps = wintypes.DWORD(), wintypes.DWORD(), Caps()
    winmm.waveInMessage(ctypes.c_void_p(-1), 0x2015, ctypes.byref(preferred), ctypes.byref(flags))  # DRVM_MAPPER_PREFERRED_GET
    names = []
    for number in range(winmm.waveInGetNumDevs()):
        failed = winmm.waveInGetDevCapsW(number, ctypes.byref(caps), ctypes.sizeof(caps))
        names.append("" if failed else caps.name)
    return (preferred.value, *names)


def list_devices() -> list[Mic]:
    """녹음에 쓸 수 있는 마이크. PortAudio 는 켤 때 한 번만 읽으므로, 꽂힌 것이 바뀌었으면 다시 읽힌다."""
    global _seen
    if sys.platform != "win32":
        return []
    with _guard:
        plugged = _plugged_inputs()     # sounddevice 는 import 할 때 목록을 읽는다. 그보다 먼저 봐야 사이에 꽂힌 것을 놓치지 않는다.
        try:
            import sounddevice as sd
        except ImportError:
            return []
        try:
            if plugged != _seen and not _streams:   # 녹음 중에 다시 읽으면 열린 녹음이 끊긴다
                if _seen is not None:
                    if sd._initialized:
                        sd._terminate()
                    sd._initialize()
                _seen = plugged
            apis, rows = sd.query_hostapis(), sd.query_devices()
        except sd.PortAudioError as exc:
            info.log(f"mic list failed: {exc}")
            return []
    devices: list[Mic] = []
    for idx, item in enumerate(rows):
        api = apis[item["hostapi"]]
        if int(item.get("max_input_channels") or 0) <= 0 or "WDM-KS" in api["name"]:
            continue
        # PortAudio 는 이 두 방식에서 윈도 기본의 별명을 맨 앞에 둔다. 별명은 윈도 말에 따라 달라 이름으로는 못 가린다.
        alias = api["name"] in ("MME", "Windows DirectSound") and not any(mic.api == api["name"] for mic in devices)
        devices.append(Mic(str(idx), str(item.get("name") or f"장치 {idx}"), api["name"], idx == api["default_input_device"], alias))
    return devices


def same_name(one: str, other: str) -> bool:
    short, long = sorted((one, other), key=len)
    return short == long or (len(short) == MME_NAME_MAX and long.startswith(short))


def choices(devices: list[Mic]) -> list[Choice]:
    groups: list[list[Mic]] = []
    for mic in devices:
        if mic.alias:
            continue
        for group in groups:
            # 한 방식 안에 같은 이름이 둘이면 서로 다른 마이크다.
            if all(same_name(mic.name, one.name) and mic.api != one.api for one in group):
                group.append(mic)
                break
        else:
            groups.append([mic])
    found: list[Choice] = []
    for group in groups:
        name = max((mic.name for mic in group), key=len)
        twins = sum(choice.name == name for choice in found)
        found.append(Choice(f"{name} ({twins + 1}번째)" if twins else name, name, group))
    return found


def named(devices: list[Mic], name: str) -> list[Choice]:
    return [choice for choice in choices(devices) if same_name(choice.name, name)]


def find_mic(devices: list[Mic], name: str, api: str = "", nth: int = 0) -> Mic | None:
    """기억한 이름의 지금 번호. 이름이 똑같은 것이 여럿이면 고를 때의 차례(nth)로 가린다."""
    hits = named(devices, name)
    if not hits:
        return None
    choice = hits[min(nth, len(hits) - 1)]

    def rank(mic: Mic) -> tuple[bool, bool]:
        # 잘린 이름이 다른 마이크와 겹치면 그 방식으로는 어느 것인지 모른다. 이름이 하나로 떨어지는 방식을 먼저 쓴다.
        unclear = sum(one.api == mic.api and not one.alias and same_name(one.name, choice.name) for one in devices) > 1
        return unclear, mic.api != api

    return min(choice.mics, key=rank)


def full_name(devices: list[Mic], mic: Mic) -> str:
    return next((choice.name for choice in choices(devices) if mic in choice.mics), mic.name)


def short_name(name: str) -> str:
    """「마이크(AU05)」 → 「AU05」. 뒤에 「마이크」를 붙여 말할 때 쓴다."""
    inside = re.match(r"(?:마이크|Microphone) ?\((.+?)\)?$", name)
    return inside.group(1) if inside else name


PREFER_MIC = ("usb audio", "usb", "마이크", "microphone", "headset", "헤드셋", "wireless")
AVOID_MIC = ("stereo mix", "스테레오 믹스", "what u hear", "loopback", "케이블 출력")


def pick_device_id(devices: list, selected: str = "") -> str:
    """이름을 아직 기억하지 않았을 때 쓸 번호. 옛 설정의 번호가 있으면 그것, 없으면 마이크다운 첫 기기."""
    if selected and any(item[0] == selected for item in devices):
        return selected
    usable = [(did, name) for did, name, *_ in devices if not any(tok in name.lower() for tok in AVOID_MIC)]
    if not usable:
        usable = [item[:2] for item in devices]
    for did, name in usable:
        lower = name.lower()
        if any(tok in lower for tok in PREFER_MIC):
            return did
    return usable[0][0] if usable else ""


def level_from_block(samples) -> float:
    flat: list[float] = []
    try:
        import numpy as np

        data = np.asarray(samples, dtype="float32").reshape(-1)
        if data.size == 0:
            return 0.0
        peak = float(np.max(np.abs(data)))
        rms = float(np.sqrt(np.mean(np.square(data))))
        return float(min(1.0, max(0.0, max(peak * 2.4, rms * 14))))
    except ImportError:
        for item in samples:
            if hasattr(item, "__iter__") and not isinstance(item, (str, bytes)):
                flat.extend(float(x) for x in item)
            else:
                flat.append(float(item))
        if not flat:
            return 0.0
        peak = max(abs(x) for x in flat)
        rms = (sum(x * x for x in flat) / len(flat)) ** 0.5
        return float(min(1.0, max(0.0, max(peak * 2.4, rms * 14))))


def friendly_record_error(exc: BaseException) -> RuntimeError:
    text = str(exc)
    if any(token in text for token in ("WDM-KS", "Blocking API", "Invalid device", "device -1", "PaErrorCode")):
        return RuntimeError(NO_MIC)
    return RuntimeError(
        "마이크를 열지 못했습니다. 다른 앱이 쓰고 있는지 보고, 윈도우 소리 설정에서 입력을 확인해 주세요."
    )


def record_wav(
    dest: Path,
    seconds: float,
    pick: Callable[[list], str] = pick_device_id,
    should_stop: Callable[[], bool] | None = None,
    on_level: Callable[[float], None] | None = None,
) -> None:
    """pick 은 지금 꽂힌 마이크 목록을 받아 들을 마이크의 번호를 돌려준다."""
    global _streams
    if sys.platform != "win32":
        raise RuntimeError("녹음은 윈도우에서만 됩니다")
    try:
        import numpy as np
        import sounddevice as sd
    except ImportError as exc:
        raise RuntimeError("녹음 준비 파일이 없습니다. requirements-windows.txt 를 설치하세요.") from exc

    with _guard:
        usable = list_devices()
        if not usable:
            raise RuntimeError(NO_MIC)
        chosen = pick(usable)
        _streams += 1           # 여기부터 닫을 때까지 목록을 다시 읽지 않아 번호가 그대로다

    samplerate = 16000
    device: int | None = int(chosen) if chosen.isdigit() else None
    frames: list[np.ndarray] = []
    chunk = 1024

    def callback(indata, _frames, _time, status):  # type: ignore[no-untyped-def]
        frames.append(indata.copy())
        if on_level:
            on_level(level_from_block(indata))

    try:
        with sd.InputStream(
            samplerate=samplerate,
            channels=1,
            dtype="float32",
            device=device,
            blocksize=chunk,
            callback=callback,
        ):
            import time

            started = time.monotonic()
            while time.monotonic() - started < seconds:
                if should_stop and should_stop():
                    break
                time.sleep(0.05)
    except Exception as exc:
        raise friendly_record_error(exc) from exc
    finally:
        with _guard:
            _streams -= 1

    if not frames:
        raise RuntimeError("소리가 녹음되지 않았습니다")
    audio = np.concatenate(frames, axis=0)
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
    dest.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(dest), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(samplerate)
        wav.writeframes(pcm)
