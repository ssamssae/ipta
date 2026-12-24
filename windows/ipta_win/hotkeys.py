from __future__ import annotations

import sys
import threading
from collections.abc import Callable

DEFAULT_TOGGLE = "alt+d"
DEFAULT_CANCEL = "alt+shift+c"

_MOD = {
    "alt": 0x0001,
    "ctrl": 0x0002,
    "control": 0x0002,
    "shift": 0x0004,
    "win": 0x0008,
}


# 아무 앱도 쓰지 않는 글쇠다. Alt 를 누른 동안 이것을 한 번 치면 윈도가 「Alt 만 눌렀다 뗐다」로 보지 않는다.
# 그대로 두면 새 메모장 같은 앱이 메뉴로 넘어가서, 뒤이은 Ctrl+V 가 글 칸에 들어가지 않는다(T-261224-044).
MASK_VK = 0xE8


def mask_alt(user32) -> None:
    user32.keybd_event(MASK_VK, 0, 0, 0)
    user32.keybd_event(MASK_VK, 0, 2, 0)


def parse_hotkey(spec: str) -> tuple[int, int]:
    parts = [p for p in spec.lower().replace(" ", "").split("+") if p]
    mods = 0
    key = ""
    for part in parts:
        if part in _MOD:
            mods |= _MOD[part]
        else:
            key = part
    if len(key) != 1 or not key.isalpha():
        raise ValueError(f"지원하지 않는 단축키: {spec}")
    vk = ord(key.upper())
    return mods, vk


def label(spec: str) -> str:
    parts = [p for p in spec.lower().replace(" ", "").split("+") if p]
    out = ""
    for part in parts:
        out += {"alt": "Alt+", "ctrl": "Ctrl+", "control": "Ctrl+", "shift": "Shift+", "win": "Win+"}.get(part, part.upper())
    return out


class HotkeyListener:
    def __init__(self, toggle: str, cancel: str, on_toggle: Callable[[], None], on_cancel: Callable[[], None]):
        self.toggle = toggle
        self.cancel = cancel
        self.on_toggle = on_toggle
        self.on_cancel = on_cancel
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if sys.platform != "win32":
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        WM_HOTKEY = 0x0312
        QS_ALLINPUT = 0x04FF
        toggle_mods, toggle_vk = parse_hotkey(self.toggle)
        cancel_mods, cancel_vk = parse_hotkey(self.cancel)
        if not user32.RegisterHotKey(None, 1, toggle_mods, toggle_vk):
            return
        if not user32.RegisterHotKey(None, 2, cancel_mods, cancel_vk):
            user32.UnregisterHotKey(None, 1)
            return
        try:
            msg = wintypes.MSG()
            while not self._stop.is_set():
                got = user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1)
                if got and msg.message == WM_HOTKEY:
                    # 단축키의 글자는 앱에 가지 않아서, 앱에는 Alt 만 눌렀다 뗀 것으로 보인다. 떼기 전에 가린다.
                    if (toggle_mods if msg.wParam == 1 else cancel_mods) & _MOD["alt"]:
                        mask_alt(user32)
                    if msg.wParam == 1:
                        self.on_toggle()
                    elif msg.wParam == 2:
                        self.on_cancel()
                else:
                    # 새 소식이 오면 바로 깬다. 0.05초씩 자면 손을 뗀 뒤에 가리게 된다.
                    user32.MsgWaitForMultipleObjects(0, None, False, 50, QS_ALLINPUT)
        finally:
            user32.UnregisterHotKey(None, 1)
            user32.UnregisterHotKey(None, 2)
