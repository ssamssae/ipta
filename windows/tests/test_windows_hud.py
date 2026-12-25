#!/usr/bin/env python3
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ipta_win import paste, transcribe
from ipta_win.selftest import check
from ipta_win import hud as wave
from ipta_win.hud import hud_geometry, hud_title
from ipta_win.winhide import CREATE_NO_WINDOW, hidden_kwargs


class FakeCanvas:
    """그리라고 받은 것을 적어 두기만 한다."""

    def __init__(self) -> None:
        self.items: list[tuple] = []

    def delete(self, _tag) -> None:
        self.items = []

    def __getattr__(self, name):
        return lambda *xy, **kw: self.items.append((name.removeprefix("create_"), xy, kw))

    def bars(self) -> list[tuple]:
        return [xy for kind, xy, kw in self.items if kind == "rectangle" and kw.get("fill") == wave.WAVE]

    def texts(self) -> list[str]:
        return [kw["text"] for kind, _xy, kw in self.items if kind == "text"]


def main() -> int:
    failed = 0
    failed += check("hud centered, 130 above work area bottom", hud_geometry((0, 0, 1280, 720)) == "376x60+452+590")
    failed += check("hud on a monitor at the upper left", hud_geometry((-342, -1440, 2218, -40)) == "376x60+750+-170")
    failed += check("negative x keeps +- form", hud_geometry((-1920, 0, 0, 1040)) == "376x60+-1148+910")
    levels = [0.0] * wave.HUD_BARS
    for value in (0.5, 7, -1):
        wave.push_level(levels, value)
    failed += check("wave flows left and stays 28 long", len(levels) == 28 and levels[-3:] == [0.5, 1.0, 0.0] and levels[0] == 0.0)
    canvas = FakeCanvas()
    wave.draw_hud(canvas, "recording", 3, levels)
    bars = canvas.bars()
    failed += check("28 bars like the other computers", len(bars) == 28 and bars[0][0] == 152 and bars[-1][2] == 318)
    failed += check("loud bar is tall, quiet bar is 3", bars[-2][3] - bars[-2][1] == 38 and bars[-1][3] - bars[-1][1] == 3)
    failed += check("bars grow from the middle", all(abs((b[1] + b[3]) / 2 - 30) < 0.01 for b in bars))
    failed += check("recording text", canvas.texts() == ["듣는 중"])
    failed += check("stop button is there", any(kw.get("tags") == "stop" for _k, _xy, kw in canvas.items))
    failed += check("wave does not run into the stop button", bars[-1][2] < wave.STOP_X)
    wave.draw_hud(canvas, "transcribing", 3, levels)
    failed += check("no wave while transcribing", not canvas.bars() and canvas.texts() == ["받아적는 중…"])
    failed += check("recording title", hud_title("recording") == "듣는 중")
    failed += check("polish title", hud_title("polishing") == "다듬는 중…")
    failed += check("last 30 seconds are counted", hud_title("recording", wave.info.MAX_SECONDS - 29) == "29초 남음")
    failed += check("31 seconds left is not counted", hud_title("recording", wave.info.MAX_SECONDS - 31) == "듣는 중")
    failed += check("no cursor monitor off windows", sys.platform == "win32" or wave.cursor_work_area() is None)
    failed += check("own title ipta", paste.looks_own_title("입타"))
    failed += check("cursor is not own", not paste.looks_own_title("Cursor"))
    failed += check("telegram cursor chat is not ide", not paste.looks_cursor_ide("Cursor 헤르메스"))
    failed += check("cursor ide title", paste.looks_cursor_ide("app.py - Cursor"))
    failed += check("telegram title", paste.looks_telegram("Cursor 헤르메스"))
    failed += check("telegram cursor chat title", paste.looks_telegram_cursor_chat("‎Cursor 헤르메스 – (6)"))
    failed += check("lock empty off windows", paste.lock_target() == 0 or sys.platform == "win32")
    failed += check("skip own paste note", paste.COPIED_ONLY.startswith("복사"))
    src = Path(transcribe.__file__).read_text(encoding="utf-8")
    failed += check("whisper hides console", "hidden_kwargs" in src)
    kwargs = hidden_kwargs()
    if sys.platform == "win32":
        failed += check("hidden flag", int(kwargs.get("creationflags") or 0) & CREATE_NO_WINDOW == CREATE_NO_WINDOW)
    else:
        failed += check("hidden kwargs empty off windows", "creationflags" not in kwargs)
    ui_src = (ROOT / "ipta_win" / "ui.py").read_text(encoding="utf-8")
    failed += check("old top-left hud gone", "+80+40" not in ui_src)
    failed += check("hud uses geometry helper", "hud_geometry(wave.cursor_work_area() or screen)" in ui_src)
    failed += check("old seven-step meter gone", "range(7)" not in ui_src)
    failed += check("hud helper bottom", "HUD_BOTTOM" in (ROOT / "ipta_win" / "hud.py").read_text(encoding="utf-8"))
    print(f"failed={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
