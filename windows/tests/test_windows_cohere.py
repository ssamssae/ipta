"""Cohere Transcribe routing: silence, fallback, hash, cancel, and the old whisper model."""
from __future__ import annotations

import io
import os
import sys
import tempfile
import threading
import time
import unittest
import wave
from array import array
from pathlib import Path
from unittest.mock import patch

from ipta_win import info, models, transcribe
from ipta_win.app import AppState
from ipta_win.cohere_engine import SPEECH_RMS_FLOOR, CohereEngine, speech_present


def write_wav(path: Path, samples: list[int], rate: int = 16000) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(array("h", samples).tobytes())


class SpeechGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_silence_is_empty_and_does_not_start_the_server(self):
        wav = self.root / "silence.wav"
        write_wav(wav, [0] * 16000 * 3)
        self.assertFalse(speech_present(wav))
        started = []

        def argv(port, key):
            started.append((port, key))
            return [sys.executable, "-c", "import time; time.sleep(30)"]

        engine = CohereEngine(Path(sys.executable), self.root / "text.gguf", self.root / "audio.gguf", argv_fn=argv)
        self.addCleanup(engine.cancel)
        self.assertEqual(engine.transcribe(wav), "")
        self.assertEqual(engine.last_reason, "no-speech")
        self.assertEqual(started, [])

    def test_quiet_bench_floor_keeps_audible_samples(self):
        wav = self.root / "tone.wav"
        write_wav(wav, [40] * 1600)
        self.assertGreaterEqual(40, SPEECH_RMS_FLOOR)
        self.assertTrue(speech_present(wav))
        quiet = self.root / "below.wav"
        write_wav(quiet, [10] * 1600)
        self.assertFalse(speech_present(quiet))


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.old = os.environ.get("IPTA_SUPPORT_DIR")
        os.environ["IPTA_SUPPORT_DIR"] = str(self.root / "support")
        self.addCleanup(self.restore_support)
        self.logs: list[str] = []
        self.addCleanup(patch.stopall)

    def restore_support(self):
        if self.old is None:
            os.environ.pop("IPTA_SUPPORT_DIR", None)
        else:
            os.environ["IPTA_SUPPORT_DIR"] = self.old

    def loud(self) -> Path:
        path = self.root / "loud.wav"
        write_wav(path, [8000] * 1600)
        return path

    def test_server_start_failure_uses_whisper_once(self):
        engine = CohereEngine(
            Path(sys.executable), self.root / "text.gguf", self.root / "audio.gguf",
            argv_fn=lambda port, key: [sys.executable, "-c", "import sys; sys.exit(3)"],
        )
        self.addCleanup(engine.cancel)
        with patch.object(transcribe, "_cohere_engine", return_value=engine), \
                patch.object(transcribe, "_raw_transcribe", return_value="위스퍼") as raw, \
                patch.object(info, "log", side_effect=self.logs.append):
            self.assertEqual(transcribe.transcribe(self.loud()), "위스퍼")
        raw.assert_called_once()
        self.assertTrue(any(line == "engine=whisper reason=start-failed" for line in self.logs))
        self.assertFalse(any("위스퍼" in line for line in self.logs))

    def test_old_whisper_model_still_transcribes(self):
        whisper = info.model_path()
        whisper.parent.mkdir(parents=True, exist_ok=True)
        whisper.write_bytes(b"legacy-whisper")
        with patch.object(transcribe, "_raw_transcribe", return_value="옛 모델") as raw, \
                patch.object(info, "log", side_effect=self.logs.append):
            self.assertEqual(transcribe.transcribe(self.loud()), "옛 모델")
        raw.assert_called_once()
        self.assertIn("engine=whisper reason=cohere-model-missing", self.logs)
        self.assertEqual(whisper.read_bytes(), b"legacy-whisper")

    def test_cancel_stops_the_request_and_does_not_fall_back(self):
        flag = self.root / "posted"
        script = self.root / "slow_server.py"
        script.write_text(
            "import sys, time\n"
            "from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer\n"
            "port = flag = None\n"
            "args = sys.argv[1:]\n"
            "i = 0\n"
            "while i < len(args):\n"
            "    if args[i] == '--port':\n"
            "        port = int(args[i+1]); i += 2\n"
            "    elif args[i] == '--flag':\n"
            "        flag = args[i+1]; i += 2\n"
            "    else:\n"
            "        i += 1\n"
            "class H(BaseHTTPRequestHandler):\n"
            "    def do_GET(self):\n"
            "        self.send_response(200); self.end_headers(); self.wfile.write(b'ok')\n"
            "    def do_POST(self):\n"
            "        n = int(self.headers.get('Content-Length', '0') or 0)\n"
            "        if n: self.rfile.read(n)\n"
            "        if flag: open(flag, 'w').close()\n"
            "        time.sleep(30)\n"
            "        body = b'{\"text\":\"late\"}'\n"
            "        self.send_response(200)\n"
            "        self.send_header('Content-Length', str(len(body)))\n"
            "        self.end_headers(); self.wfile.write(body)\n"
            "    def log_message(self, *args):\n"
            "        return\n"
            "ThreadingHTTPServer(('127.0.0.1', port), H).serve_forever()\n",
            encoding="utf-8",
        )
        engine = CohereEngine(
            Path(sys.executable), self.root / "text.gguf", self.root / "audio.gguf", timeout=30,
            argv_fn=lambda port, key: [sys.executable, str(script), "--port", str(port), "--flag", str(flag)],
        )
        self.addCleanup(engine.cancel)
        errors = []
        previous = transcribe._cohere
        transcribe._cohere = engine
        self.addCleanup(lambda: setattr(transcribe, "_cohere", previous))

        def work():
            try:
                transcribe.transcribe(self.loud())
            except RuntimeError as exc:
                errors.append(str(exc))

        with patch.object(transcribe, "_cohere_engine", return_value=engine), \
                patch.object(transcribe, "_raw_transcribe", side_effect=AssertionError("whisper fallback")):
            thread = threading.Thread(target=work)
            thread.start()
            deadline = time.monotonic() + 5
            while not flag.exists() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertTrue(flag.exists())
            transcribe.cancel()
            thread.join(2)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, ["받아쓰기를 취소했습니다"])
        self.assertTrue(engine._proc is None or engine._proc.poll() is not None)

    def test_default_argv_is_loopback_and_uses_a_fresh_key_slot(self):
        engine = CohereEngine(Path("llama-server.exe"), Path("text.gguf"), Path("audio.gguf"))
        self.addCleanup(engine.cancel)
        argv = engine.argv(18977, "local-test-key")
        self.assertEqual(argv[argv.index("--host") + 1], "127.0.0.1")
        self.assertEqual(argv[argv.index("--api-key") + 1], "local-test-key")
        self.assertIn("--no-webui", argv)
        self.assertNotIn("0.0.0.0", " ".join(argv))


class CohereDownloadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.old = os.environ.get("IPTA_SUPPORT_DIR")
        os.environ["IPTA_SUPPORT_DIR"] = str(Path(self.tmp.name) / "support")
        self.addCleanup(self.restore_support)
        self.text = b"cohere-text"
        self.audio = b"cohere-audio"
        self.addCleanup(patch.stopall)
        patch.object(info, "COHERE_TEXT_BYTES", len(self.text)).start()
        patch.object(info, "COHERE_AUDIO_BYTES", len(self.audio)).start()
        patch.object(info, "COHERE_TEXT_SHA256", __import__("hashlib").sha256(self.text).hexdigest()).start()
        patch.object(info, "COHERE_AUDIO_SHA256", __import__("hashlib").sha256(self.audio).hexdigest()).start()

    def restore_support(self):
        if self.old is None:
            os.environ.pop("IPTA_SUPPORT_DIR", None)
        else:
            os.environ["IPTA_SUPPORT_DIR"] = self.old

    def opener(self, audio: bytes):
        def open_url(req, **kwargs):
            if req.full_url == info.COHERE_TEXT_URL:
                return io.BytesIO(self.text)
            if req.full_url == info.COHERE_AUDIO_URL:
                return io.BytesIO(audio)
            raise AssertionError(req.full_url)
        return open_url

    def test_bad_sha_is_rejected_and_whisper_file_stays(self):
        whisper = info.model_path()
        whisper.parent.mkdir(parents=True, exist_ok=True)
        whisper.write_bytes(b"keep-whisper")
        err = models.download(opener=self.opener(b"x" * len(self.audio)))
        self.assertIn("손상", err)
        self.assertEqual(info.cohere_text_path().read_bytes(), self.text)
        self.assertFalse(info.cohere_audio_path().exists())
        self.assertEqual(whisper.read_bytes(), b"keep-whisper")
        self.assertFalse(info.cohere_audio_path().with_suffix(".part").exists())

    def test_verified_pair_skips_network(self):
        self.assertIsNone(models.download(opener=self.opener(self.audio)))
        self.assertIsNone(models.download(opener=lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("network"))))

    def test_whisper_user_can_keep_dictating_while_the_new_model_downloads(self):
        state = AppState()
        state.model_ready = True
        with patch.object(models, "whisper_size_ready", return_value=True), \
                patch.object(models, "cohere_size_ready", return_value=False), \
                patch("ipta_win.app.threading.Thread") as thread:
            state.download_model()
            self.assertEqual(state.phase, "idle")
            self.assertTrue(state.download_active)
            state.download_model()
            self.assertEqual(thread.call_count, 1)


class PinTests(unittest.TestCase):
    def test_pinned_digests_and_separated_llama_helpers(self):
        self.assertEqual(info.COHERE_TEXT_BYTES, 89_563_136)
        self.assertEqual(info.COHERE_AUDIO_BYTES, 383_457_888)
        self.assertEqual(info.COHERE_BYTES, 473_021_024)
        self.assertEqual(info.COHERE_TEXT_SHA256, "27564359d217fecf66bbc587108004176dadd4d0bfd7b7bde99013da72caba03")
        self.assertEqual(info.COHERE_AUDIO_SHA256, "d62d82cb2613505342c83d78e0fee9d4b63aaad858f7c6d71a899e1e1f94c569")
        script = Path(__file__).resolve().parents[1] / "scripts" / "build_windows.ps1"
        text = script.read_text(encoding="utf-8")
        self.assertIn("63ccde3d7ab97c0d8e9dfcead4d800dfe32d4fdd23c761b6d66bf1f04f44ad7d", text)
        self.assertIn("Helpers/llama", text)
        self.assertIn("llama-server.exe must stay inside Helpers/llama", text)


if __name__ == "__main__":
    unittest.main()
