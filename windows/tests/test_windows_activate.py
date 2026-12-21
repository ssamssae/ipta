#!/usr/bin/env python3
"""T-261221-075: 입타가 대상 창을 앞으로 꺼낼 때 최대화된 창을 작은 창으로 되돌리지 않는다.

바이브키(Alt+D)로 받아쓰기를 시작하면 ui.py 가 activate_hwnd 를 부른다. 예전에는
ShowWindow(hwnd, SW_RESTORE=9) 를 무조건 불러 최대화된 에고 라이트·크롬 창이 작아졌다.
"""
from __future__ import annotations

import ctypes
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ipta_win import paste

SW_SHOW = 5
SW_RESTORE = 9


class FakeUser32:
    def __init__(self, iconic: bool) -> None:
        self.iconic = iconic
        self.show_calls: list[tuple[int, int]] = []
        self.foreground = 0

    def IsWindow(self, hwnd):
        return 1

    def IsIconic(self, hwnd):
        return 1 if self.iconic else 0

    def ShowWindow(self, hwnd, cmd):
        self.show_calls.append((hwnd, cmd))
        return 1

    def keybd_event(self, *args):
        return None

    def GetForegroundWindow(self):
        return self.foreground

    def GetWindowThreadProcessId(self, hwnd, pid):
        return 1

    def AttachThreadInput(self, *args):
        return 1

    def BringWindowToTop(self, hwnd):
        return 1

    def SetForegroundWindow(self, hwnd):
        self.foreground = hwnd
        return 1


class FakeKernel32:
    def GetCurrentThreadId(self):
        return 2


class FakeWindll:
    def __init__(self, user32: FakeUser32) -> None:
        self.user32 = user32
        self.kernel32 = FakeKernel32()


def activate(user32: FakeUser32, hwnd: int = 4242) -> bool:
    with patch.object(paste.sys, "platform", "win32"), patch.object(ctypes, "windll", FakeWindll(user32), create=True):
        return paste.activate_hwnd(hwnd)


class ActivateKeepsWindowSize(unittest.TestCase):
    def test_maximized_window_is_not_restored(self):
        user32 = FakeUser32(iconic=False)
        self.assertTrue(activate(user32))
        cmds = [cmd for _hwnd, cmd in user32.show_calls]
        self.assertNotIn(SW_RESTORE, cmds)
        self.assertEqual(cmds, [SW_SHOW])

    def test_minimized_window_is_restored(self):
        user32 = FakeUser32(iconic=True)
        self.assertTrue(activate(user32))
        self.assertEqual([cmd for _hwnd, cmd in user32.show_calls], [SW_RESTORE])

    def test_show_command_rule(self):
        self.assertEqual(paste.show_command(iconic=True), SW_RESTORE)
        self.assertEqual(paste.show_command(iconic=False), SW_SHOW)


if __name__ == "__main__":
    unittest.main()
