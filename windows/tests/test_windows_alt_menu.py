#!/usr/bin/env python3
"""T-261224-044: 받아 적은 글이 윈도 메모장에 들어가지 않던 문제.

Alt 만 눌렀다 떼면 새 메모장은 메뉴로 넘어간다. 그 상태의 Ctrl+V 는 글 칸에 들어가지 않는다.
2026-12-24 진짜 메모장에서 쟀다: Alt 를 혼자 누른 횟수가 0·2번이면 48자, 1·3번이면 0자.
"""
from __future__ import annotations

import ctypes
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ipta_win import hotkeys, paste

ALT = 0x12
NOTEPAD = 4242


class Notepad:
    """맨 앞 메모장처럼 군다. Alt 를 누른 동안 다른 글쇠가 없었으면 뗄 때 메뉴가 켜지거나 꺼진다."""

    def __init__(self, foreground: int = NOTEPAD) -> None:
        self.foreground = foreground
        self.menu = False
        self.alone = False
        self.events: list[object] = []
        self.messages: list[tuple[int, int]] = []
        self.on_idle = lambda: None

    def keybd_event(self, vk, _scan, flags, _extra):
        self.events.append((vk, "up" if flags & 2 else "down"))
        if vk != ALT:
            self.alone = False
        elif not flags & 2:
            self.alone = True
        elif self.alone:
            self.menu = not self.menu

    def IsWindow(self, _hwnd):
        return 1

    def IsIconic(self, _hwnd):
        return 0

    def ShowWindow(self, _hwnd, _cmd):
        return 1

    def GetForegroundWindow(self):
        return self.foreground

    def GetWindowThreadProcessId(self, _hwnd, _pid):
        return 1

    def AttachThreadInput(self, *_args):
        return 1

    def BringWindowToTop(self, _hwnd):
        return 1

    def SetForegroundWindow(self, hwnd):
        self.foreground = hwnd
        return 1

    def RegisterHotKey(self, *_args):
        return 1

    def UnregisterHotKey(self, *_args):
        return 1

    def PeekMessageW(self, pointer, *_args):
        if not self.messages:
            return 0
        pointer._obj.message, pointer._obj.wParam = self.messages.pop(0)
        return 1

    def MsgWaitForMultipleObjects(self, *_args):
        self.on_idle()
        return 0


class Windll:
    def __init__(self, user32: Notepad) -> None:
        self.user32 = user32
        self.kernel32 = type("Kernel32", (), {"GetCurrentThreadId": staticmethod(lambda: 2)})()


def on_windows(user32: Notepad):
    return patch.object(ctypes, "windll", Windll(user32), create=True)


def press(user32: Notepad, hotkey_id: int, toggle: str = "alt+d", cancel: str = "alt+shift+c") -> None:
    """단축키 하나를 누른다. 글자는 입타가 가져가고 앱에는 Alt 만 간다. 입타가 처리한 뒤에 손을 뗀다."""
    listener = hotkeys.HotkeyListener(
        toggle, cancel,
        on_toggle=lambda: user32.events.append("toggle"),
        on_cancel=lambda: user32.events.append("cancel"),
    )
    user32.on_idle = listener._stop.set
    user32.keybd_event(ALT, 0, 0, 0)
    user32.messages.append((0x0312, hotkey_id))
    with on_windows(user32):
        listener._loop()
    user32.keybd_event(ALT, 0, 2, 0)


def activate(user32: Notepad) -> bool:
    with patch.object(paste.sys, "platform", "win32"), on_windows(user32):
        return paste.activate_hwnd(NOTEPAD)


class AltDoesNotOpenTheMenu(unittest.TestCase):
    def test_lone_alt_opens_the_menu_in_this_model(self):
        notepad = Notepad()
        notepad.keybd_event(ALT, 0, 0, 0)
        notepad.keybd_event(ALT, 0, 2, 0)
        self.assertTrue(notepad.menu)

    def test_menu_stays_closed_after_each_step_of_a_dictation(self):
        notepad = Notepad()
        for step in (lambda: press(notepad, 1), lambda: activate(notepad), lambda: press(notepad, 1), lambda: activate(notepad)):
            step()
            self.assertFalse(notepad.menu)
        self.assertEqual(notepad.events.count("toggle"), 2)

    def test_cancel_hotkey_keeps_the_menu_closed(self):
        notepad = Notepad()
        press(notepad, 2)
        self.assertFalse(notepad.menu)
        self.assertIn("cancel", notepad.events)

    def test_front_window_gets_no_alt(self):
        notepad = Notepad()
        self.assertTrue(activate(notepad))
        self.assertEqual(notepad.events, [])

    def test_window_behind_is_brought_forward_without_the_menu(self):
        notepad = Notepad(foreground=7)
        self.assertTrue(activate(notepad))
        self.assertEqual(notepad.foreground, NOTEPAD)
        self.assertIn((ALT, "down"), notepad.events)
        self.assertFalse(notepad.menu)

    def test_hotkey_without_alt_sends_nothing(self):
        notepad = Notepad()
        press(notepad, 1, toggle="ctrl+d")
        self.assertNotIn((hotkeys.MASK_VK, "down"), notepad.events)


if __name__ == "__main__":
    unittest.main()
