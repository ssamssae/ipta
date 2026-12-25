#!/usr/bin/env python3
"""스피커로 소리 보내기 검사. 앱과 같은 소스를 컴파일해, 이 맥 안의 가짜 스피커하고만 주고받는다."""
import json
import math
import os
from pathlib import Path
import socket
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'Tests/SpeakerRelay'))
sys.dont_write_bytecode = True
from fake_cast import FakeCast, PLAYER, IDLE_SCREEN  # noqa: E402

HARNESS = None


def setUpModule():
    global HARNESS, BUILD
    BUILD = tempfile.TemporaryDirectory(prefix='ipta-relay-')
    HARNESS = Path(BUILD.name) / 'harness'
    subprocess.run(['swiftc', '-swift-version', '5', str(ROOT / 'App/Sources/CastLink.swift'),
                    str(ROOT / 'App/Sources/SpeakerRelay.swift'), str(ROOT / 'Tests/SpeakerRelay/main.swift'),
                    '-o', str(HARNESS)], check=True)


def tearDownModule():
    BUILD.cleanup()


def wav(seconds=0.3, rate=24000):
    frames = b''.join(struct.pack('<h', round(8000 * math.sin(i / 9))) for i in range(int(rate * seconds)))
    return (b'RIFF' + struct.pack('<I', 36 + len(frames)) + b'WAVEfmt ' + struct.pack('<IHHIIHH', 16, 1, 1, rate, rate * 2, 2, 16)
            + b'data' + struct.pack('<I', len(frames)) + frames)


class Relay(unittest.TestCase):
    def begin(self, limit=None, address=None, **fake):
        temp = tempfile.TemporaryDirectory(prefix='ipta-relay-', dir='/tmp')
        self.addCleanup(temp.cleanup)
        self.cast = FakeCast(temp.name, **fake)
        self.addCleanup(self.cast.close)
        self.folder = Path(temp.name) / 'relay'
        self.socket = self.folder / 'relay.sock'
        self.log = open(Path(temp.name) / 'log', 'w+')
        self.addCleanup(self.log.close)
        self.process = self.spawn(address or f'127.0.0.1:{self.cast.port}', limit)
        self.assertEqual(self.process.stdout.readline(), 'ready\n')

    def spawn(self, address, limit=None):
        env = {**os.environ, **({'PLAY_LIMIT': str(limit)} if limit else {})}
        process = subprocess.Popen([str(HARNESS), 'serve', str(self.folder), '가짜 스피커', address],
                                   stdout=subprocess.PIPE, stderr=self.log, text=True, env=env)

        def stop():
            process.terminate(); process.wait(5); process.stdout.close()
        self.addCleanup(stop)
        return process

    def raw(self, data, wait=20):
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(wait)
            client.connect(str(self.socket))
            client.sendall(data)
            return json.loads(client.makefile().readline() or 'null')

    def ask(self, audio=None, wait=20, **head):
        if audio is not None:
            head.setdefault('bytes', len(audio))
        return self.raw(json.dumps(head).encode() + b'\n' + (audio or b''), wait)

    def play(self, **head):
        return self.ask(wav(), action='play', **head)

    def logged(self):
        self.log.flush()
        return Path(self.log.name).read_text()


class PlayTests(Relay):
    def test_plays_once_and_waits_for_the_end(self):
        self.begin()
        began = time.monotonic()
        reply = self.play(timeout=20)
        self.assertEqual((reply['result'], reply['finished'], reply['speaker']), ('pass', True, '가짜 스피커'))
        self.assertGreaterEqual(time.monotonic() - began, self.cast.seconds)
        self.assertEqual(len(self.cast.played), 1)
        url, kind, body = self.cast.played[0]
        self.assertEqual((kind, body[4:8]), ('audio/mp4', b'ftyp'))
        self.assertEqual((self.cast.count('LAUNCH'), self.cast.count('LOAD'), self.cast.count('STOP')), (1, 1, 0))
        # 파일은 재생하는 동안에만 열려 있다.
        with self.assertRaises((urllib.error.URLError, OSError)):
            urllib.request.urlopen(url, timeout=2)

    def test_second_sound_reuses_the_connection_and_the_player(self):
        self.begin()
        for _ in range(3):
            self.assertEqual(self.play()['result'], 'pass')
        self.assertEqual((self.cast.connections, self.cast.count('LAUNCH'), self.cast.count('LOAD')), (1, 1, 3))
        self.assertGreaterEqual(self.cast.pongs, 1)

    def test_sounds_wait_in_line_and_never_overlap(self):
        self.begin()
        replies = []
        threads = [threading.Thread(target=lambda: replies.append(self.play(timeout=30))) for _ in range(5)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual([r['result'] for r in replies], ['pass'] * 5)
        self.assertEqual((len(self.cast.played), self.cast.overlap), (5, 1))

    def test_music_of_others_is_never_touched(self):
        ours = {'appId': PLAYER, 'displayName': 'x', 'sessionId': 's', 'transportId': 't',
                'namespaces': [{'name': 'urn:x-cast:com.google.cast.media'}]}
        for app, state in ((FakeCast.other(), 'PLAYING'), (FakeCast.other(), 'PAUSED'), (ours, 'PLAYING'),
                           (ours, 'PAUSED'), (ours, 'BUFFERING')):
            with self.subTest(app=app['appId'], state=state):
                media = [{'mediaSessionId': 1, 'playerState': state, 'media': {'contentId': 'http://192.0.2.1/song'}}]
                self.begin(app=app, media=media)
                self.assertEqual(self.play(), {'result': 'error', 'error_code': 'existing_media_preserved'})
                self.assertEqual([c for c in self.cast.commands if c != 'CONNECT'], [])
                self.assertEqual(self.cast.played, [])

    def test_idle_screen_counts_as_free(self):
        self.begin(app={'appId': IDLE_SCREEN, 'sessionId': 'b', 'transportId': 'b', 'namespaces': []})
        self.assertEqual(self.play()['result'], 'pass')

    def test_one_retry_only_when_the_speaker_rejects_our_file(self):
        self.begin(mode='load_failed_once')
        self.assertEqual(self.play()['result'], 'pass')
        self.assertEqual((self.cast.count('LOAD'), len(self.cast.played)), (2, 1))
        for mode in ('load_failed', 'error', 'no_fetch'):
            with self.subTest(mode=mode):
                self.begin(mode=mode)
                self.assertEqual(self.play()['error_code'], 'cast_playback_error')
                self.assertEqual(self.cast.count('LOAD'), 2)

    def test_another_app_taking_over_is_not_fought(self):
        self.begin(mode='taken_over')
        self.assertEqual(self.play()['error_code'], 'cast_playback_interrupted')
        self.assertEqual((self.cast.count('LOAD'), self.cast.count('STOP')), (1, 0))
        self.assertEqual(self.cast.app['sessionId'], 'other-session')

    def test_a_sound_that_never_ends_is_stopped_and_not_replayed(self):
        self.begin(mode='never_ends', limit=2)
        self.assertEqual(self.play()['error_code'], 'cast_playback_timeout')
        self.assertEqual(self.cast.count('LOAD'), 1)
        time.sleep(0.2)
        self.assertEqual(self.cast.count('STOP'), 1)

    def test_dropped_and_silent_connections_are_replaced(self):
        self.begin()
        self.assertEqual(self.play()['result'], 'pass')
        self.cast.drop()
        self.assertEqual(self.play()['result'], 'pass')
        self.assertEqual(self.cast.connections, 2)
        old = self.cast.clients[:]
        self.cast.mute = True
        threading.Timer(2, lambda: setattr(self.cast, 'mute', False)).start()
        self.assertEqual(self.play()['result'], 'pass')
        self.assertEqual((self.cast.connections, len(old)), (3, 1))

    def test_late_requests_and_gone_callers_make_no_sound(self):
        self.begin(seconds=1.5)
        first = threading.Thread(target=self.play)
        first.start(); time.sleep(0.6)
        with socket.socket(socket.AF_UNIX) as client:  # 줄에 서 있다가 끊는다
            client.connect(str(self.socket))
            audio = wav()
            client.sendall(json.dumps({'action': 'play', 'bytes': len(audio)}).encode() + b'\n' + audio)
            time.sleep(0.2)
        self.assertEqual(self.play(timeout=0.3)['error_code'], 'relay_expired')
        first.join()
        self.assertEqual(len(self.cast.played), 1)
        self.assertIn('caller_gone', self.logged())

    def test_unreachable_speaker_is_reported(self):
        with socket.create_server(('127.0.0.1', 0)) as closed:
            port = closed.getsockname()[1]
        self.begin(address=f'127.0.0.1:{port}')
        self.assertEqual(self.play(timeout=30)['error_code'], 'speaker_unreachable')
        self.assertIn('speaker relay play: speaker_unreachable', self.logged())


class PausedAppTests(Relay):
    def release(self, states, **extra):
        media = [{'mediaSessionId': i, 'playerState': state} for i, state in enumerate(states)]
        self.begin(app=FakeCast.other(), media=media, **extra)
        return self.ask(action='release_paused')['output']

    def test_only_a_paused_app_is_closed(self):
        self.assertEqual(self.release(['PAUSED']), {'result': 'cleared', 'app': '다른 음악'})
        self.assertEqual(self.cast.count('STOP'), 1)
        self.assertEqual(self.play()['result'], 'pass')
        for states in (['PLAYING'], ['BUFFERING'], ['IDLE'], [], ['PAUSED', 'PLAYING']):
            with self.subTest(states=states):
                self.assertEqual(self.release(states)['result'], 'kept')
                self.assertEqual(self.cast.count('STOP'), 0)

    def test_unreadable_media_is_kept_and_an_idle_speaker_is_idle(self):
        self.assertEqual(self.release(['PAUSED'], mode='silent_media')['result'], 'kept')
        self.assertEqual(self.cast.count('STOP'), 0)
        self.begin()
        self.assertEqual(self.ask(action='release_paused')['output'], {'result': 'idle', 'app': ''})


class SocketTests(Relay):
    def test_socket_is_private_and_status_makes_no_sound(self):
        self.begin()
        self.assertEqual(stat.S_IMODE(self.folder.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.socket.stat().st_mode), 0o600)
        reply = self.ask(action='status')
        self.assertEqual((reply['result'], reply['speaker'], reply['waiting']), ('pass', '가짜 스피커', 0))
        self.assertEqual([c for c in self.cast.commands if c != 'CONNECT'], [])

    def test_bad_requests_are_refused_without_a_sound(self):
        self.begin()
        audio = wav()
        cases = [(b'nonsense\n', 'invalid_request'), (b'[]\n', 'invalid_request'), (b'{"a":"' + b'x' * 4000 + b'"}\n', 'invalid_request'),
                 (b'{"action":"run"}\n', 'unknown_action'), (b'{}\n', 'unknown_action'),
                 (b'{"action":"play"}\n', 'invalid_audio'), (b'{"action":"play","bytes":17000000}\n', 'invalid_audio'),
                 (b'{"action":"play","bytes":-1}\n', 'invalid_audio'),
                 (b'{"action":"play","bytes":100}\n' + b'x' * 100, 'invalid_audio'),
                 (b'{"action":"play","timeout":0,"bytes":%d}\n' % len(audio) + audio, 'invalid_timeout'),
                 (b'{"action":"play","timeout":301,"bytes":%d}\n' % len(audio) + audio, 'invalid_timeout')]
        for data, code in cases:
            with self.subTest(data=data[:40]):
                self.assertEqual(self.raw(data), {'result': 'error', 'error_code': code})
        big = b'{"action":"play","timeout":0,"bytes":4000000}\n' + b'x' * 4_000_000  # 보내는 도중에 거절당해도 이유를 읽는다
        self.assertEqual(self.raw(big)['error_code'], 'invalid_timeout')
        broken = audio[:12] + b'\0' * 60  # 머리만 WAV
        self.assertEqual(self.ask(broken, action='play')['error_code'], 'audio_encoding_failed')
        self.assertEqual(self.cast.played, [])
        self.assertEqual(self.play()['result'], 'pass')

    def test_callers_that_hang_up_do_not_stop_the_relay(self):
        self.begin()
        for data in (b'', b'{', b'{"action":"status"}\n', b'{"action":"play","bytes":9000}\nRIFF') * 20:
            with socket.socket(socket.AF_UNIX) as client:
                client.connect(str(self.socket))
                try:
                    client.sendall(data)
                except BrokenPipeError:
                    pass
        self.assertEqual(self.play()['result'], 'pass')
        self.assertIsNone(self.process.poll())

    def test_a_long_line_is_refused(self):
        self.begin(seconds=1)
        replies = []
        threads = [threading.Thread(target=lambda: replies.append(self.play(timeout=30))) for _ in range(11)]
        [t.start() for t in threads]; [t.join() for t in threads]
        codes = [r.get('error_code') for r in replies]
        self.assertGreaterEqual(codes.count('relay_busy'), 2)
        self.assertEqual(codes.count(None), len(self.cast.played))
        self.assertEqual(set(codes), {None, 'relay_busy'})

    def test_a_second_copy_does_not_take_the_socket(self):
        self.begin()
        other = self.spawn(f'127.0.0.1:{self.cast.port}')
        self.assertEqual(other.wait(5), 3)
        self.assertIn('relay_already_running', self.logged())
        self.assertEqual(self.play()['result'], 'pass')

    def test_a_leftover_socket_file_is_replaced(self):
        self.begin()
        self.process.kill(); self.process.wait()
        self.assertTrue(self.socket.exists())
        self.assertEqual(self.spawn(f'127.0.0.1:{self.cast.port}').stdout.readline(), 'ready\n')
        self.assertEqual(self.play()['result'], 'pass')


class PartsTests(unittest.TestCase):
    def test_message_settings_and_off_checks(self):
        done = subprocess.run([str(HARNESS), 'checks'], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertGreater(done.stdout.count('PASS'), 20)
        self.assertNotIn('FAIL', done.stdout)


if __name__ == '__main__':
    unittest.main()
