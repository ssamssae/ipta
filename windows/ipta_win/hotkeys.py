from __future__ import annotations

import sys
import threading
import time
from collections.abc import Callable

DEFAULT_TOGGLE = "alt+d"
DEFAULT_CANCEL = "alt+shift+c"
MOD_NOREPEAT = 0x4000          # 키를 누르고 있을 때 켜짐·꺼짐이 되풀이되지 않게 한다
EXTERNAL_EVENT = "Local\\IptaToggle"
EXTERNAL_GAP_SECONDS = 0.35    # 이보다 빨리 다시 온 바깥 신호는 같은 누름으로 본다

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
        if not user32.RegisterHotKey(None, 1, toggle_mods | MOD_NOREPEAT, toggle_vk):
            return
        if not user32.RegisterHotKey(None, 2, cancel_mods | MOD_NOREPEAT, cancel_vk):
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


class ExternalToggle:
    """다른 프로그램(키패드 단추 등)이 이름 있는 신호를 켜면 시작/정지한다. 키보드 신호를 쓰지 않으므로
    키보드·마우스 공유 프로그램이 다른 컴퓨터로 넘기지 않는다."""

    def __init__(self, on_toggle: Callable[[], None], clock: Callable[[], float] = time.monotonic):
        self.on_toggle = on_toggle
        self._clock = clock
        self._last = float("-inf")
        self._stop = threading.Event()

    def fire(self) -> bool:
        now = self._clock()
        if now - self._last < EXTERNAL_GAP_SECONDS:
            return False
        self._last = now
        self.on_toggle()
        return True

    def start(self) -> None:
        if sys.platform == "win32":
            threading.Thread(target=self._loop, daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateEventW.restype = wintypes.HANDLE
        kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel32.CreateEventW(None, False, False, EXTERNAL_EVENT)
        if not handle:
            return
        try:
            while not self._stop.is_set():
                if kernel32.WaitForSingleObject(handle, 500) == 0:
                    self.fire()
        finally:
            kernel32.CloseHandle(handle)
