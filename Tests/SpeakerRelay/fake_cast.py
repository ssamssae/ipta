"""이 맥 안에서만 도는 가짜 캐스트 스피커. 진짜 스피커로는 아무것도 보내지 않는다."""
import json
import socket
import ssl
import struct
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

PLAYER, IDLE_SCREEN = 'CC1AD845', 'E8C28D3C'
NS = 'urn:x-cast:com.google.cast.'


def certificate(folder):
    key, cert = Path(folder) / 'key.pem', Path(folder) / 'cert.pem'
    subprocess.run(['/usr/bin/openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '2', '-subj', '/CN=fake',
                    '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True)
    return key, cert


def varint(n):
    out = b''
    while n > 0x7f:
        out += bytes([n & 0x7f | 0x80]); n >>= 7
    return out + bytes([n])


def encode(source, destination, namespace, payload):
    body = b'\x08\x00'
    for field, text in ((2, source), (3, destination), (4, namespace)):
        raw = text.encode()
        body += bytes([field << 3 | 2]) + varint(len(raw)) + raw
    raw = payload.encode()
    body += b'\x28\x00' + bytes([6 << 3 | 2]) + varint(len(raw)) + raw
    return struct.pack('>I', len(body)) + body


def decode(body):
    at, out = 0, {}

    def number():
        nonlocal at
        value = shift = 0
        while True:
            b = body[at]; at += 1
            value |= (b & 0x7f) << shift; shift += 7
            if not b & 0x80:
                return value
    while at < len(body):
        key = number()
        if key & 7 == 0:
            out[key >> 3] = number()
        else:
            size = number()
            out[key >> 3] = body[at:at + size].decode(); at += size
    return out


class FakeCast:
    """mode: ok · load_failed_once · load_failed · error · silent_media · taken_over · never_ends · no_fetch"""

    def __init__(self, folder, mode='ok', app=None, media=None, seconds=0.2):
        self.mode, self.app, self.media, self.seconds = mode, app, media or [], seconds
        self.commands, self.played, self.overlap, self.playing = [], [], 0, 0
        self.pongs = 0
        self.mute = False      # 연결은 살아 있는데 답이 없는 상태
        self.connections = 0
        self.session = 40
        self.lock = threading.RLock()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        key, cert = certificate(folder)
        context.load_cert_chain(cert, key)
        self.server = socket.create_server(('127.0.0.1', 0))
        self.port = self.server.getsockname()[1]
        self.context = context
        self.clients = []
        threading.Thread(target=self._accept, daemon=True).start()

    # ---- 모양
    @staticmethod
    def other(name='다른 음악', app='2DB7CC49'):
        return {'appId': app, 'displayName': name, 'sessionId': 'other-session', 'transportId': 'other-transport',
                'namespaces': [{'name': NS + 'media'}]}

    def launch(self):
        self.app = {'appId': PLAYER, 'displayName': 'Default Media Receiver', 'sessionId': 'ours-%d' % self.session,
                    'transportId': 'transport-%d' % self.session, 'namespaces': [{'name': NS + 'media'}]}
        self.media = []

    def count(self, kind):
        with self.lock:
            return sum(1 for item in self.commands if item == kind)

    def close(self):
        self.server.close()
        self.drop()

    def drop(self):
        for client in self.clients:
            for call in (lambda: client.shutdown(socket.SHUT_RDWR), client.close):
                try:
                    call()
                except OSError:
                    pass
        self.clients = []

    # ---- 통신
    def _accept(self):
        while True:
            try:
                raw, _ = self.server.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(raw,), daemon=True).start()

    def _serve(self, raw):
        try:
            client = self.context.wrap_socket(raw, server_side=True)
        except (OSError, ssl.SSLError):
            return
        self.connections += 1
        self.clients.append(client)
        write = threading.Lock()

        def send(source, namespace, body):
            if self.mute:
                return
            with write:
                try:
                    client.sendall(encode(source, '*', NS + namespace, json.dumps(body)))
                except OSError:
                    pass
        send('receiver-0', 'tp.heartbeat', {'type': 'PING'})
        reader = client.makefile('rb')
        while True:
            try:
                head = reader.read(4)
                if len(head) < 4:
                    return
                message = decode(reader.read(struct.unpack('>I', head)[0]))
            except (OSError, ValueError, IndexError):
                return
            self._handle(message, send)

    def _receiver(self, request=0):
        status = {'volume': {'level': 0.5}}
        if self.app:
            status['applications'] = [self.app]
        return {'type': 'RECEIVER_STATUS', 'requestId': request, 'status': status}

    def _handle(self, message, send):
        body = json.loads(message[6]); kind = body.get('type'); request = body.get('requestId', 0)
        with self.lock:
            if kind == 'PONG':
                self.pongs += 1
                return
            if kind == 'PING':
                return send('receiver-0', 'tp.heartbeat', {'type': 'PONG'})
            if kind != 'GET_STATUS':
                self.commands.append(kind)
            if message[4] == NS + 'receiver':
                if kind == 'LAUNCH':
                    self.launch()
                    send('receiver-0', 'receiver', self._receiver(0))
                elif kind == 'STOP':
                    if self.app and body.get('sessionId') == self.app['sessionId']:
                        self.app, self.media = None, []
                return send('receiver-0', 'receiver', self._receiver(request))
            if message[4] != NS + 'media' or not self.app or message[3] != self.app['transportId']:
                return
            transport = self.app['transportId']
            if kind == 'GET_STATUS':
                if self.mode != 'silent_media':
                    send(transport, 'media', {'type': 'MEDIA_STATUS', 'requestId': request, 'status': self.media})
            elif kind == 'LOAD':
                if self.mode in ('load_failed', 'load_failed_once'):
                    if self.mode == 'load_failed_once':
                        self.mode = 'ok'
                    return send(transport, 'media', {'type': 'LOAD_FAILED', 'requestId': request})
                threading.Thread(target=self._play, args=(transport, body, request, send), daemon=True).start()

    def _play(self, transport, body, request, send):
        with self.lock:
            stale, self.session = self.session, self.session + 1
            session, url = self.session, body['media']['contentId']
            self.playing += 1
            self.overlap = max(self.overlap, self.playing)

        def status(state, request=0, reason=None, session=session, media=True):
            row = {'mediaSessionId': session, 'playerState': state}
            if reason:
                row['idleReason'] = reason
            if media:
                row['media'] = {'contentId': url}
            with self.lock:
                self.media = [row] if state != 'IDLE' else []
            send(transport, 'media', {'type': 'MEDIA_STATUS', 'requestId': request, 'status': [row]})
        try:
            # 지난 재생의 늦은 「끝남」이 먼저 온다. 이번 재생이 끝난 것으로 세면 안 된다.
            send(transport, 'media', {'type': 'MEDIA_STATUS', 'requestId': 0, 'status': [
                {'mediaSessionId': stale, 'playerState': 'IDLE', 'idleReason': 'FINISHED'}]})
            status('BUFFERING', request)
            if self.mode == 'error':
                return status('IDLE', reason='ERROR', media=False)
            if self.mode != 'no_fetch':
                with urllib.request.urlopen(url, timeout=5) as reply:
                    self.played.append((url, reply.headers['Content-Type'], reply.read()))
            status('PLAYING')
            time.sleep(self.seconds)
            if self.mode == 'taken_over':
                with self.lock:
                    self.app, self.media = self.other(), [{'mediaSessionId': 1, 'playerState': 'PLAYING'}]
                return send('receiver-0', 'receiver', self._receiver(0))
            if self.mode == 'never_ends':
                return
            status('IDLE', reason='FINISHED', media=False)
        finally:
            with self.lock:
                self.playing -= 1
