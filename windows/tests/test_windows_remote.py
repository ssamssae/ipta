"""글을 다른 컴퓨터로 보내는 길과 바깥 시작 신호 (T-261225-155)."""
from __future__ import annotations
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ipta_win import hotkeys, remote
from ipta_win.app import AppState

FAKE = '''import sys
from pathlib import Path
mode, place = sys.argv[1], Path(sys.argv[0]).parent
if mode == "begin":
    print((place / "where").read_text()); sys.exit(0)
if mode == "hud":
    (place / "hud").write_text(sys.argv[2] + "\\n" + sys.stdin.read()); sys.exit(0)
(place / "got").write_bytes(sys.argv[2].encode() + b"|" + sys.stdin.buffer.read())
answer = (place / "answer").read_text()
sys.exit(3) if answer == "fail" else print(answer)
'''


class RemoteTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        (self.dir / "fake.py").write_text(FAKE)
        self.command = [sys.executable, str(self.dir / "fake.py")]

    def finish(self, where: str, answer: str = "pasted", said: str = "안녕하세요 \"따옴표\"\n둘째 줄", **over):
        (self.dir / "where").write_text(where); (self.dir / "answer").write_text(answer)
        state = AppState(**over)
        state.remote_job = remote.RemoteJob(self.command)
        with patch("ipta_win.app.transcribe.transcribe", return_value=said), \
                patch("ipta_win.app.paste.paste_into_foreground", return_value="여기") as here, \
                patch("ipta_win.app.paste.copy_text") as copied, patch.object(state.personal, "remember"):
            state.finish_wav(Path("/unused.wav"), state._job)
        got = self.dir / "got"
        return state, here, copied, got.read_bytes().decode() if got.exists() else None

    def test_text_goes_to_the_other_computer_only(self):
        state, here, copied, got = self.finish("desk-b")
        here.assert_not_called(); copied.assert_not_called()
        self.assertEqual(got, "desk-b|" + state.transcript)
        self.assertIn("둘째 줄", got)
        self.assertIn("desk-b", state.last_paste_note)

    def test_local_screen_keeps_the_old_way(self):
        _state, here, _copied, got = self.finish("local")
        here.assert_called_once(); self.assertIsNone(got)

    def test_failed_send_never_pastes_here_but_keeps_the_text(self):
        for where, answer in (("desk-b", "fail"), ("", "pasted"), ("desk-b", "이상한 답")):
            with self.subTest(where=where, answer=answer):
                state, here, copied, _got = self.finish(where, answer)
                here.assert_not_called(); copied.assert_called_once()
                self.assertIn("보내지 못했습니다", state.last_paste_note)

    def test_moved_window_is_reported_as_copied(self):
        state, _here, _copied, _got = self.finish("desk-c", "copied")
        self.assertIn("복사해 두었습니다", state.last_paste_note)

    def test_silence_sends_nothing(self):
        _state, here, _copied, got = self.finish("desk-b", said="  ")
        here.assert_not_called(); self.assertIsNone(got)

    def test_only_the_outside_signal_uses_the_command(self):
        for external, command, expected in ((True, ["x"], True), (False, ["x"], False), (True, [], False)):
            with self.subTest(external=external, command=command):
                state = AppState(model_ready=True, remote_command=command)
                with patch("ipta_win.app.remote.RemoteJob") as job, patch("ipta_win.app.transcribe.prepare"), \
                        patch("ipta_win.app.threading.Thread"), patch("ipta_win.app.paste.lock_target", return_value=1), \
                        patch("ipta_win.app.paste.is_cursor_window", return_value=False), patch("ipta_win.app.paste.process_name", return_value=""):
                    state.external_toggle() if external else state.toggle()
                self.assertEqual(job.called, expected)
                self.assertEqual(state.phase, "recording")
                state.external_toggle()
                self.assertTrue(state._stop_record)

    def hud(self, states, where="desk-b", finish=None):
        (self.dir / "where").write_text(where)
        seen = iter(states); last = [states[-1]]
        def state():
            last[0] = next(seen, last[0]); return last[0]
        job = remote.RemoteJob(self.command, state=state); job.target()
        if finish:
            time.sleep(0.4); job.finish(finish)
        for _ in range(60):
            if (self.dir / "hud").exists(): break
            time.sleep(0.05)
        return (self.dir / "hud").read_text().split("\n") if (self.dir / "hud").exists() else None

    def test_other_screen_shows_level_phase_and_result(self):
        lines = self.hud([("recording", 0.1), ("recording", 7), ("transcribing", 0), ("idle", 0)], finish="pasted")
        self.assertEqual(lines[:4], ["desk-b", "recording 0.10", "recording 1.00", "transcribing 0.00"])
        self.assertEqual(lines[-2:], ["end pasted", ""])

    def test_cancel_and_error_close_the_other_screen(self):
        for phase in ("cancel", "error"):
            (self.dir / "hud").unlink(missing_ok=True)
            self.assertEqual(self.hud([("recording", 0.2), (phase, 0)])[-2], f"end {phase}")

    def test_no_screen_for_this_computer(self):
        self.assertIsNone(self.hud([("recording", 0.2)], where="local", finish="pasted"))

    def test_silence_closes_the_other_screen(self):
        state = AppState(); state.remote_job = Mock(); state.remote_job.target.return_value = "desk-b"
        with patch("ipta_win.app.transcribe.transcribe", return_value=" "):
            state.finish_wav(Path("/unused.wav"), state._job)
        state.remote_job.finish.assert_called_once_with("empty")

    def test_bad_settings_turn_it_off(self):
        for bad in (None, "", "wsl.exe", [], ["a", ""], [1], {"a": 1}):
            self.assertEqual(remote.command_from({"remote_output_command": bad}), [])
        self.assertEqual(remote.command_from({"remote_output_command": ["a", "b"]}), ["a", "b"])

    def test_repeated_signal_counts_once(self):
        now = [10.0]; hit = Mock()
        toggle = hotkeys.ExternalToggle(hit, clock=lambda: now[0])
        self.assertTrue(toggle.fire())
        for step in (0.03, 0.15, 0.3):
            now[0] = 10.0 + step; self.assertFalse(toggle.fire())
        now[0] = 10.6; self.assertTrue(toggle.fire())
        self.assertEqual(hit.call_count, 2)

    def test_held_hotkey_does_not_repeat(self):
        source = Path(hotkeys.__file__).read_text(encoding="utf-8")
        self.assertEqual(source.count("| MOD_NOREPEAT,"), 2)


if __name__ == "__main__":
    unittest.main()
