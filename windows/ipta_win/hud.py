"""듣는 동안 화면 아래에 뜨는 물결 표시.

글을 받는 다른 컴퓨터에 뜨는 표시와 같은 모양이다(T-261225-155). 크기·색·막대 수·흐르는 빠르기를 바꿀 때는 그쪽도 같이 바꾼다.
여기에만 있는 것은 오른쪽의 멈춤 단추다.
"""
from __future__ import annotations

import sys

from . import info

HUD_WIDTH = 376          # 다른 컴퓨터 표시 340 + 멈춤 단추 36
HUD_HEIGHT = 60
HUD_BOTTOM = 130         # 작업 영역 아래 끝에서 표시 위 끝까지
HUD_BARS = 28
HUD_STEP_MS = 80
BACK = "#171717"
CLEAR = "#010203"        # 이 색은 화면에 비친다(둥근 모서리 바깥)
WAVE = "#ff9500"
DOT = "#ff4500"
STOP_X = 340


def hud_geometry(area: tuple[int, int, int, int]) -> str:
    """area = 화면 작업 영역 (왼쪽, 위, 오른쪽, 아래). 왼쪽·위 모니터는 음수라 「+-342」 꼴로 적는다."""
    left, _top, right, bottom = area
    return f"{HUD_WIDTH}x{HUD_HEIGHT}+{left + (right - left - HUD_WIDTH) // 2}+{bottom - HUD_BOTTOM}"


def cursor_work_area() -> tuple[int, int, int, int] | None:
    """화살표가 있는 모니터의 작업 영역. 윈도가 아니거나 못 재면 None."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]

    user32 = ctypes.WinDLL("user32")
    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user32.MonitorFromPoint.restype = wintypes.HANDLE
    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MonitorInfo)]
    point, found = wintypes.POINT(), MonitorInfo(size=ctypes.sizeof(MonitorInfo))
    if not user32.GetCursorPos(ctypes.byref(point)) or not user32.GetMonitorInfoW(user32.MonitorFromPoint(point, 2), ctypes.byref(found)):
        return None
    return found.work.left, found.work.top, found.work.right, found.work.bottom


def hud_title(phase: str, elapsed: float = 0) -> str:
    if phase == "recording":
        remaining = info.MAX_SECONDS - elapsed
        return "듣는 중" if remaining > 30 else f"{max(0, remaining):.0f}초 남음"
    return {"transcribing": "받아적는 중…", "polishing": "다듬는 중…"}.get(phase, "입타")


def push_level(levels: list[float], level: float) -> None:
    """물결을 한 칸 왼쪽으로 흘리고 새 소리 크기를 오른쪽 끝에 넣는다."""
    levels.append(min(1.0, max(0.0, level)))
    del levels[:-HUD_BARS]


def draw_hud(canvas, phase: str, elapsed: float, levels: list[float], note: str = "") -> None:
    """note 는 고른 마이크가 없어 다른 것으로 듣는다는 말이다. 있을 때만 아래에 한 줄로 적는다."""
    recording = phase == "recording"
    canvas.delete("all")
    w, h, r = HUD_WIDTH, HUD_HEIGHT, 28
    for x, y, start in ((0, 0, 90), (w - r - 1, 0, 0), (w - r - 1, h - r - 1, 270), (0, h - r - 1, 180)):
        canvas.create_arc(x, y, x + r, y + r, start=start, extent=90, fill=BACK, outline=BACK)
    canvas.create_rectangle(r // 2, 0, w - r // 2, h, fill=BACK, outline=BACK)
    canvas.create_rectangle(0, r // 2, w, h - r // 2, fill=BACK, outline=BACK)
    if recording:
        canvas.create_oval(20, 25, 31, 36, fill=DOT, outline="")
        for i, level in enumerate(levels):
            tall = max(3, level * 38)
            canvas.create_rectangle(152 + i * 6, 30 - tall / 2, 156 + i * 6, 30 + tall / 2, fill=WAVE, outline="")
    canvas.create_text(38 if recording else 18, 30, text=hud_title(phase, elapsed), anchor="w", fill="white", font=("맑은 고딕", 12, "bold"))
    if recording and note:
        canvas.create_text(18, 52, text=note, anchor="w", fill="#ffd60a", font=("맑은 고딕", 8))
    canvas.create_oval(STOP_X, 19, STOP_X + 22, 41, fill="#3f3f46", outline="", tags="stop")
    canvas.create_rectangle(STOP_X + 7, 26, STOP_X + 15, 34, fill="#f5f5f5", outline="", tags="stop")
