"""마이크를 번호가 아니라 이름으로 기억한다 (T-261227-112).

가짜 PC 는 2026-12-27 제우스에서 읽은 진짜 목록의 꼴을 따른다. MME 는 윈도 기본 마이크를 맨 앞에 두고 이름을 31자에서
자르며, PortAudio 는 켤 때 읽은 목록을 들고 있지만 MME 번호는 여는 순간의 윈도 순서로 열린다.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ipta_win import audio, hud, info
from ipta_win.app import AppState

AU05, WEBCAM, ROOM = "마이크(AU05)", "마이크(Realtek USB MIC)", "마이크(USB AUDIO DEVICE)"
CABLE = "CABLE Output(VB-Audio Virtual Cable)"
HEAD_X, HEAD_Y = "Headset Microphone (Logitech G Pro X)", "Headset Microphone (Logitech G Pro Y)"


class Plug:
    """꽂힌 마이크 하나. 이름이 같아도 서로 다른 물건이다."""

    def __init__(self, name: str):
        self.name = name


class Frames:
    def copy(self): return self
    def __mul__(self, _other): return self
    def astype(self, _kind): return self
    def tobytes(self): return b"\0" * 3200


NUMPY = SimpleNamespace(concatenate=lambda frames, axis: Frames(), clip=lambda a, *_args: a)


class FakePc:
    """꽂힌 마이크와, 그것을 켤 때 한 번 읽어 둔 sounddevice."""

    PortAudioError = type("PortAudioError", (Exception,), {})

    def __init__(self, *plugs: Plug):
        self.plugs = list(plugs)      # 맨 앞이 윈도 기본 마이크
        self.heard: list[str | Plug] = []
        self.reads = 0
        self.broken = False
        self.on_open = lambda: None
        self._initialized = 1
        self._read()

    def _read(self) -> None:
        self.apis = [{"name": n, "default_input_device": -1} for n in ("MME", "Windows DirectSound", "Windows WASAPI", "Windows WDM-KS")]
        self.rows: list[dict] = []
        by_name = sorted(self.plugs, key=lambda p: p.name)
        if self.plugs:
            self._add(0, "Microsoft 사운드 매퍼 - Input", None)
            for place, plug in enumerate(self.plugs):
                self._add(0, plug.name[:31], place)
            self.apis[0]["default_input_device"] = 1
        self.rows.append({"name": "스피커(소리 나가는 곳)", "hostapi": 0, "max_input_channels": 0, "plug": None})
        if self.plugs:
            self.apis[1]["default_input_device"] = len(self.rows)
            self._add(1, "주 사운드 캡처 드라이버", None)
            for plug in self.plugs:
                self._add(1, plug.name, plug)
        for plug in by_name:
            self._add(2, plug.name, plug)
        for plug in by_name:
            self._add(3, plug.name.replace("(", " (", 1), plug)

    def _add(self, api: int, name: str, plug) -> None:
        self.rows.append({"name": name, "hostapi": api, "max_input_channels": 1, "plug": plug})

    def _initialize(self) -> None:
        if self.broken:
            raise self.PortAudioError("Error initializing PortAudio")
        self._initialized += 1
        self.reads += 1
        self._read()

    def _terminate(self) -> None:
        if not self._initialized:
            raise self.PortAudioError("PortAudio not initialized")
        self._initialized -= 1

    def query_devices(self): return [dict(row) for row in self.rows]
    def query_hostapis(self): return tuple(dict(api) for api in self.apis)
    def plugged_inputs(self): return (0, *(plug.name[:31] for plug in self.plugs))

    def InputStream(self, *, device, callback, **_kwargs):
        pc = self

        class Stream:
            def __enter__(self):
                plug = pc.rows[device]["plug"]
                if plug is None:                 # 「윈도 기본」 별명
                    plug = pc.plugs[0]
                elif isinstance(plug, int):      # MME 는 여는 순간의 윈도 순서를 따른다
                    plug = pc.plugs[plug]
                pc.heard.append(plug)
                pc.on_open()
                callback(Frames(), 1600, None, None)
                return self

            def __exit__(self, *_args): return False

        return Stream()


class MicrophoneTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.enterContext(patch.dict(os.environ, IPTA_SUPPORT_DIR=folder.name))
        self.enterContext(patch.object(sys, "platform", "win32"))
        self.enterContext(patch.object(audio, "level_from_block", return_value=0.5))
        self.enterContext(patch("ipta_win.app.transcribe.prepare"))
        self.enterContext(patch("ipta_win.app.selection.capture", return_value=None))
        for name in ("lock_target", "find_cursor_window", "find_telegram_cursor_chat"):
            self.enterContext(patch(f"ipta_win.app.paste.{name}", return_value=0))
        self.enterContext(patch("ipta_win.app.paste.process_name", return_value=""))

    def settings(self) -> dict:
        return json.loads((self.dir / "settings.json").read_text(encoding="utf-8"))

    def write(self, **data) -> None:
        (self.dir / "settings.json").write_text(json.dumps(data), encoding="utf-8")

    def launch(self, *plugs: Plug) -> tuple[FakePc, AppState]:
        """입타를 새로 켠다. PortAudio 도 새로 목록을 읽는다."""
        pc = FakePc(*plugs)
        modules = patch.dict(sys.modules, sounddevice=pc, numpy=NUMPY)
        modules.start(); self.addCleanup(modules.stop)
        for name, value in (("_plugged_inputs", pc.plugged_inputs), ("_seen", None)):
            patcher = patch.object(audio, name, value, create=True)
            patcher.start(); self.addCleanup(patcher.stop)
        state = AppState()
        state.load_settings()
        state.model_ready = True
        return pc, state

    def listen(self, pc: FakePc, state: AppState):
        """받아쓰기를 한 번 하고, 실제로 들은 마이크를 돌려준다."""
        done = threading.Event()
        pc.on_open = state.stop_and_transcribe
        with patch.object(state, "finish_wav", side_effect=lambda *_: done.set()):
            state.start()
            self.assertTrue(done.wait(5), state.last_error)
        return pc.heard[-1]

    def pick(self, state: AppState, label: str) -> None:
        state.set_mic(next(c for c in audio.choices(state.devices) if c.label == label))

    # 번호가 밀려도 같은 마이크

    def test_same_mic_after_a_webcam_shifts_the_numbers(self):
        self.write(selected_device_id="1")
        au05, room = Plug(AU05), Plug(ROOM)
        pc, state = self.launch(au05, room)
        self.assertIs(self.listen(pc, state), au05)
        webcam = Plug(WEBCAM)
        pc.plugs.insert(0, webcam)                     # 켜 둔 채로 꽂는다
        self.assertIs(self.listen(pc, state), au05)
        pc, state = self.launch(webcam, au05, room)    # 껐다 켠다
        self.assertIs(self.listen(pc, state), au05)
        self.assertEqual(state.mic_note, "")

    # 옛 설정

    def test_old_settings_get_the_name_and_keep_everything_else(self):
        self.write(selected_device_id="2", polish_enabled=True, windows_guide_seen=True, remote_output_command=["x"])
        self.launch(Plug(WEBCAM), Plug(AU05))
        data = self.settings()
        self.assertEqual((data["selected_device_name"], data["selected_device_api"]), (AU05, "MME"))
        self.assertEqual(data["selected_device_id"], "2")
        self.assertEqual((data["polish_enabled"], data["windows_guide_seen"], data["remote_output_command"]), (True, True, ["x"]))

    def test_old_settings_wait_until_a_mic_is_plugged(self):
        self.write(selected_device_id="2")
        pc, state = self.launch()
        self.assertEqual(self.settings(), {"selected_device_id": "2"})
        au05 = Plug(AU05)
        pc.plugs += [Plug(WEBCAM), au05]
        self.assertIs(self.listen(pc, state), au05)
        self.assertEqual(self.settings()["selected_device_name"], AU05)

    def test_old_number_of_the_windows_default_stays_the_windows_default(self):
        self.write(selected_device_id="0")
        first, second = Plug(AU05), Plug(ROOM)
        pc, state = self.launch(first, second)
        pc.plugs.reverse()
        self.assertIs(self.listen(pc, state), second)
        self.assertEqual((state.selected_device_name, state.mic_note), ("", ""))

    def test_first_launch_remembers_the_mic_it_starts_with(self):
        self.launch(Plug(AU05), Plug(ROOM))
        self.assertEqual(self.settings()["selected_device_name"], AU05)

    # 뽑힘과 다시 꽂힘

    def test_unplugged_mic_is_announced_kept_and_used_again(self):
        self.write(selected_device_id="2")
        webcam, au05 = Plug(WEBCAM), Plug(AU05)
        pc, state = self.launch(webcam, au05)
        pc.plugs.remove(au05)
        self.assertIs(self.listen(pc, state), webcam)
        self.assertEqual(state.mic_note, "AU05 마이크가 없어 Realtek USB MIC 마이크로 듣고 있어요")
        self.assertEqual(self.settings()["selected_device_name"], AU05)
        pc, state = self.launch(webcam)                # 뽑힌 채로 껐다 켜도 이름이 남는다
        self.assertIn("AU05 마이크가 없어", state.mic_note)
        self.assertEqual(self.settings()["selected_device_name"], AU05)
        pc.plugs.append(au05)
        self.assertIs(self.listen(pc, state), au05)
        self.assertEqual(state.mic_note, "")

    def test_windows_default_follows_windows(self):
        first, second = Plug(AU05), Plug(ROOM)
        pc, state = self.launch(first, second)
        state.set_mic(None)
        self.assertIs(self.listen(pc, state), first)
        pc.plugs.reverse()
        self.assertIs(self.listen(pc, state), second)
        self.assertEqual((state.mic_name, state.mic_note), (ROOM, ""))
        pc, state = self.launch(second, first)         # 껐다 켜도 「윈도 기본」으로 남는다
        self.assertEqual((state.selected_device_name, state.mic_name), ("", ROOM))

    # 잘린 이름과 같은 이름

    def test_cut_mme_name_is_the_same_mic(self):
        self.write(selected_device_id="2")
        au05, cable = Plug(AU05), Plug(CABLE)
        pc, state = self.launch(au05, cable)
        self.assertEqual(self.settings()["selected_device_name"], CABLE)
        pc.plugs.insert(0, Plug(WEBCAM))
        self.assertIs(self.listen(pc, state), cable)
        self.assertEqual(state.mic_name, CABLE)

    def test_two_mics_cut_to_the_same_name_are_told_apart(self):
        x, y = Plug(HEAD_X), Plug(HEAD_Y)
        pc, state = self.launch(y, x)
        self.assertEqual({c.label for c in audio.choices(state.devices)}, {HEAD_X, HEAD_Y})
        for plug in (x, y):
            self.pick(state, plug.name)
            self.assertIs(self.listen(pc, state), plug)

    def test_two_mics_with_one_name(self):
        one, two = Plug(ROOM), Plug(ROOM)
        pc, state = self.launch(one, two)
        self.assertEqual([c.label for c in audio.choices(state.devices)], [ROOM, ROOM + " (2번째)"])
        self.pick(state, ROOM + " (2번째)")
        self.assertIs(self.listen(pc, state), two)
        webcam = Plug(WEBCAM)
        pc.plugs.insert(0, webcam)
        self.assertIs(self.listen(pc, state), two)
        pc, state = self.launch(webcam, one, two)
        self.assertIs(self.listen(pc, state), two)

    # 목록 다시 읽기

    def test_list_is_read_again_only_when_it_changed(self):
        pc, state = self.launch(Plug(AU05))
        for _ in range(3):
            self.listen(pc, state)
        self.assertEqual(pc.reads, 0)
        pc.plugs.insert(0, Plug(WEBCAM))
        for _ in range(3):
            self.listen(pc, state)
        self.assertEqual(pc.reads, 1)

    def test_list_is_never_read_again_while_recording(self):
        pc, state = self.launch(Plug(AU05))
        during = []

        def plug_in_and_open_settings():
            pc.plugs.insert(0, Plug(WEBCAM))
            state.refresh_mic()
            during.append(pc.reads)
            state.stop_and_transcribe()

        done = threading.Event()
        pc.on_open = plug_in_and_open_settings
        with patch.object(state, "finish_wav", side_effect=lambda *_: done.set()):
            state.start()
            self.assertTrue(done.wait(5), state.last_error)
        self.assertEqual(during, [0])
        state.refresh_mic()
        self.assertEqual(pc.reads, 1)

    def test_failed_read_recovers_next_time(self):
        au05 = Plug(AU05)
        pc, state = self.launch(au05)
        pc.plugs.insert(0, Plug(WEBCAM))
        pc.broken = True
        state.refresh_mic()
        self.assertEqual((state.devices, state.mic_name), ([], ""))
        pc.broken = False
        self.assertIs(self.listen(pc, state), au05)

    # 화면과 기록

    def test_each_mic_is_listed_once(self):
        _pc, state = self.launch(Plug(WEBCAM), Plug(AU05), Plug(ROOM), Plug(CABLE))
        self.assertEqual([c.label for c in audio.choices(state.devices)], [WEBCAM, AU05, ROOM, CABLE])

    def test_log_says_which_mic_was_heard(self):
        pc, state = self.launch(Plug(AU05))
        self.listen(pc, state)
        line = next(x for x in info.log_path().read_text(encoding="utf-8").splitlines() if " record " in x)
        self.assertTrue(line.endswith("mic=" + AU05), line)

    def test_missing_mic_is_shown_on_the_recording_sign(self):
        texts = []
        canvas = SimpleNamespace(delete=lambda *_: None, create_text=lambda *_, **kw: texts.append(kw["text"]),
                                 create_arc=lambda *_, **__: None, create_oval=lambda *_, **__: None, create_rectangle=lambda *_, **__: None)
        hud.draw_hud(canvas, "recording", 3, [0.0] * hud.HUD_BARS, "AU05 마이크가 없어")
        self.assertEqual(texts, ["듣는 중", "AU05 마이크가 없어"])

    def test_unwritable_settings_do_not_stop_dictation(self):
        au05 = Plug(AU05)
        pc, state = self.launch(Plug(WEBCAM), au05)
        with patch("ipta_win.app.store.save", side_effect=PermissionError()):
            self.pick(state, AU05)
            self.assertIn("저장하지 못했습니다", state.last_error)
            self.assertIs(self.listen(pc, state), au05)


@unittest.skipUnless(sys.platform == "win32", "Windows Tk smoke runs on Windows CI")
class SettingsBoxSmoke(unittest.TestCase):
    def test_pick_from_the_settings_window(self):
        from ipta_win import store
        from ipta_win.ui import IptaApp
        saved = {"windows_guide_seen": True, "selected_device_name": AU05, "selected_device_api": "MME"}
        self.enterContext(patch.object(store, "load", side_effect=lambda: dict(saved)))
        self.enterContext(patch.object(store, "save", side_effect=saved.update))
        mics = [audio.Mic("0", "Microsoft 사운드 매퍼 - Input", "MME", alias=True), audio.Mic("1", WEBCAM, "MME", default=True), audio.Mic("2", ROOM, "MME")]
        self.enterContext(patch.object(audio, "list_devices", return_value=mics))
        state = AppState(selected_device_name=AU05, selected_device_api="MME")
        app = IptaApp(state)
        self.addCleanup(app.root.destroy)
        app.open_settings()
        app._refresh_now()
        self.assertEqual(list(app.mic_box["values"]), ["윈도 기본 마이크", WEBCAM, ROOM, AU05 + " · 지금 꽂혀 있지 않음"])
        self.assertEqual(app.mic_box.current(), 3)
        self.assertIn("AU05 마이크가 없어", app.mic_label["text"])
        self.assertIn("AU05 마이크가 없어", app.note["text"])
        app.mic_box.current(2)
        app.mic_box.event_generate("<<ComboboxSelected>>")
        app.root.update()
        app._refresh_now()
        self.assertEqual((saved["selected_device_name"], saved["selected_device_id"]), (ROOM, "2"))
        self.assertEqual(app.mic_label["text"], "지금 쓰는 마이크: " + ROOM)
        self.assertEqual(list(app.mic_box["values"]), ["윈도 기본 마이크", WEBCAM, ROOM])
        app.mic_box.current(0)
        app.mic_box.event_generate("<<ComboboxSelected>>")
        app.root.update()
        self.assertEqual((saved["selected_device_name"], state.mic_name), ("", WEBCAM))
        state.recording = True                         # 펼쳐 둔 채 단축키로 녹음을 시작해도 듣는 마이크는 그대로다
        app.mic_box.current(2)
        app.mic_box.event_generate("<<ComboboxSelected>>")
        app.root.update()
        app._refresh_now()
        self.assertEqual((saved["selected_device_name"], state.mic_name, app.mic_box.current()), ("", WEBCAM, 0))


if __name__ == "__main__":
    unittest.main()
