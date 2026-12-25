import Foundation
import Network

/// 이 맥의 다른 프로그램이 건넨 소리를, 설정에 적어 둔 구글 캐스트 스피커로 내보낸다.
///
/// 기본은 꺼짐이다. 스피커 이름을 적어 두지 않으면 이 파일의 어떤 것도 만들어지지 않는다
/// (소켓·로컬 네트워크·허락 창 없음).
///
/// 약속: 유닉스 소켓에 JSON 한 줄을 보내고 JSON 한 줄을 받는다. `play` 는 그 줄 바로 뒤에 WAV 바이트가 온다.
/// 파일 경로는 받지 않는다. 입타의 권한으로 남의 파일을 대신 읽어 주지 않기 위해서다.
final class SpeakerRelay {
    static let nameKey = "malgyeol.speaker.name"
    static let addressKey = "malgyeol.speaker.address"
    static let maxHeader = 2048
    static let audioBytes = 44...16_000_000
    static let maxTimeout: TimeInterval = 300
    static let maxWaiting = 8

    private let name: String
    private let address: NWEndpoint?
    private let listener: Int32
    private let readers = DispatchQueue(label: "app.ipta.speaker.read", attributes: .concurrent)
    private let worker = DispatchQueue(label: "app.ipta.speaker.work", qos: .userInitiated)
    private let lock = NSLock()
    private var waiting = 0
    private var link: CastLink?  // worker 에서만 바꾼다
    private var awake: NSObjectProtocol?

    /// 스피커 이름이 적혀 있을 때만 켠다. 아니면 nil 이고 아무 일도 하지 않는다.
    static func startIfConfigured(defaults: UserDefaults = .standard, directory: @autoclosure () -> URL) -> SpeakerRelay? {
        let name = (defaults.string(forKey: nameKey) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !name.isEmpty else { return nil }
        do {
            let relay = try SpeakerRelay(name: name, address: defaults.string(forKey: addressKey), directory: directory())
            relay.start()
            malgyeolLog("speaker relay on")
            return relay
        } catch {
            malgyeolLog("speaker relay off: \(code(of: error))")
            return nil
        }
    }

    init(name: String, address: String?, directory: URL) throws {
        self.name = name
        self.address = try Self.endpoint(address)
        listener = try Self.listen(in: directory)
    }

    private func start() {
        // 창이 없어도 맥이 앱을 재우지 않게 한다. 맥 자체의 잠자기는 막지 않는다.
        awake = ProcessInfo.processInfo.beginActivity(options: .userInitiatedAllowingIdleSystemSleep, reason: "speaker relay")
        Thread { [self] in acceptLoop() }.start()
        // 첫 소리가 늦지 않게 미리 붙어 둔다. 스피커가 꺼져 있어도 괜찮다. 다음 요청 때 다시 붙는다.
        worker.async { [self] in
            do { _ = try connected() } catch { malgyeolLog("speaker relay connect: \(Self.code(of: error))") }
        }
    }

    // MARK: 설정

    /// "192.0.2.10" 또는 "192.0.2.10:8009". 비어 있으면 이름으로 찾는다.
    static func endpoint(_ text: String?) throws -> NWEndpoint? {
        let text = (text ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
        guard !text.isEmpty else { return nil }
        let parts = text.split(separator: ":", omittingEmptySubsequences: false)
        guard parts.count <= 2, let host = IPv4Address(String(parts[0])),
              let port = NWEndpoint.Port(parts.count == 2 ? String(parts[1]) : "8009"), port.rawValue > 0 else {
            throw SpeakerError("invalid_speaker_address")
        }
        return .hostPort(host: .ipv4(host), port: port)
    }

    static func code(of error: Error) -> String { (error as? SpeakerError)?.code ?? "speaker_failed" }

    // MARK: 소켓

    private static func listen(in directory: URL) throws -> Int32 {
        do {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
            try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: directory.path)
        } catch { throw SpeakerError("relay_folder_unavailable") }
        let path = directory.appendingPathComponent("relay.sock").path
        var where_ = sockaddr_un()
        where_.sun_family = sa_family_t(AF_UNIX)
        let bytes = Array(path.utf8)
        guard bytes.count < MemoryLayout.size(ofValue: where_.sun_path) else { throw SpeakerError("relay_path_too_long") }
        withUnsafeMutableBytes(of: &where_.sun_path) { $0.copyBytes(from: bytes) }
        func with(_ call: (UnsafePointer<sockaddr>, socklen_t) -> Int32) -> Int32 {
            withUnsafePointer(to: &where_) {
                $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { call($0, socklen_t(MemoryLayout<sockaddr_un>.size)) }
            }
        }
        // 입타가 둘 떠 있으면 먼저 뜬 쪽이 맡는다.
        let probe = socket(AF_UNIX, SOCK_STREAM, 0)
        defer { Darwin.close(probe) }
        guard with({ connect(probe, $0, $1) }) != 0 else { throw SpeakerError("relay_already_running") }
        unlink(path)
        let fd = socket(AF_UNIX, SOCK_STREAM, 0)
        guard fd >= 0, with({ bind(fd, $0, $1) }) == 0, chmod(path, 0o600) == 0, Darwin.listen(fd, 128) == 0 else {
            if fd >= 0 { Darwin.close(fd) }
            throw SpeakerError("relay_socket_unavailable")
        }
        _ = fcntl(fd, F_SETFD, FD_CLOEXEC)
        return fd
    }

    private func acceptLoop() {
        while true {
            let fd = accept(listener, nil, nil)
            if fd < 0 {
                if errno == EINTR || errno == ECONNABORTED { continue }
                // 열린 파일이 너무 많은 때처럼 잠깐의 실패로 영영 멈추지 않는다.
                malgyeolLog("speaker relay accept errno=\(errno)")
                sleep(5)
                continue
            }
            // 붙자마자 끊은 쪽에는 이 설정이 실패한다. 그대로 답을 쓰면 SIGPIPE 로 앱이 꺼지므로 여기서 버린다.
            var on: Int32 = 1
            guard setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &on, socklen_t(MemoryLayout<Int32>.size)) == 0 else {
                Darwin.close(fd)
                continue
            }
            let client = Client(fd)
            guard client.sameUser else { continue }
            readers.async { [self] in take(client) }
        }
    }

    /// 요청 한 건을 읽고 검사한다. 소리 내는 일은 한 줄로 세운다.
    private func take(_ client: Client) {
        let request: Request
        do {
            request = try Request(client)
        } catch {
            client.reply(Self.failed(Self.code(of: error)))
            return client.drain()
        }
        if request.action == .status {
            let (count, connected) = lock.withLock { (waiting, link?.isOpen ?? false) }
            return client.reply(["result": "pass", "speaker": name, "connected": connected, "waiting": count])
        }
        let accepted = lock.withLock {
            guard waiting < Self.maxWaiting else { return false }
            waiting += 1
            return true
        }
        guard accepted else { return client.reply(Self.failed("relay_busy")) }
        worker.async { [self] in
            defer { lock.withLock { waiting -= 1 } }
            // 기다리는 동안 부른 쪽이 그만뒀거나 때를 놓친 소리는 내지 않는다.
            guard !client.gone else { return malgyeolLog("speaker relay \(request.action.rawValue): caller_gone") }
            do {
                guard ProcessInfo.processInfo.systemUptime < request.expires else { throw SpeakerError("relay_expired") }
                client.reply(try run(request))
            } catch {
                let code = Self.code(of: error)
                malgyeolLog("speaker relay \(request.action.rawValue): \(code)")
                client.reply(Self.failed(code))
            }
        }
    }

    private static func failed(_ code: String) -> [String: Any] { ["result": "error", "error_code": code] }

    // MARK: 하는 일

    private func run(_ request: Request) throws -> [String: Any] {
        switch request.action {
        case .status:
            return [:]
        case .play:
            let audio = try Self.encoded(request.audio)
            let start = try using { try $0.play(audio, type: "audio/mp4", suffix: ".m4a") }
            return ["result": "pass", "speaker": name, "finished": true, "cast_start_s": (start * 1000).rounded() / 1000]
        case .releasePaused:
            let done = try using { try $0.releasePaused() }
            return ["result": "pass", "speaker": name, "output": ["result": done.result, "app": done.title]]
        }
    }

    private func using<T>(_ body: (CastLink) throws -> T) throws -> T {
        let link = try connected()
        do {
            return try body(link)
        } catch let error as SpeakerError where error.code == "existing_media_preserved" {
            throw error
        } catch {
            drop()
            throw error
        }
    }

    /// 살아 있는 연결. 맥이 잠들었다 깬 뒤처럼 겉만 남은 연결은 여기서 가려내 새로 붙는다.
    private func connected() throws -> CastLink {
        if let link, link.isOpen, (try? link.receiverState(timeout: 1.5)) != nil { return link }
        drop()
        let target = try address ?? SpeakerFinder.find(name: name, timeout: 8)
        let fresh = try CastLink(to: target, timeout: 8)
        lock.withLock { link = fresh }
        return fresh
    }

    private func drop() {
        let old = lock.withLock { let old = link; link = nil; return old }
        old?.close()
    }

    /// 스피커가 WAV 를 끝까지 못 트는 일이 있어 AAC 로 바꿔 보낸다. 맥에 들어 있는 afconvert 를 쓴다.
    private static func encoded(_ wav: Data) throws -> Data {
        let files = FileManager.default
        let folder = files.temporaryDirectory.appendingPathComponent("ipta-speaker-\(UUID().uuidString)", isDirectory: true)
        defer { try? files.removeItem(at: folder) }
        do {
            try files.createDirectory(at: folder, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
            let source = folder.appendingPathComponent("in.wav"), target = folder.appendingPathComponent("out.m4a")
            try wav.write(to: source)
            let convert = Process()
            convert.executableURL = URL(fileURLWithPath: "/usr/bin/afconvert")
            convert.arguments = ["-f", "m4af", "-d", "aac@44100", "-b", "64000", source.path, target.path]
            convert.standardInput = FileHandle.nullDevice
            convert.standardOutput = FileHandle.nullDevice
            convert.standardError = FileHandle.nullDevice
            let done = DispatchSemaphore(value: 0)
            convert.terminationHandler = { _ in done.signal() }
            try convert.run()
            guard done.wait(timeout: .now() + 15) == .success else {
                convert.terminate()
                throw SpeakerError("audio_encoding_failed")
            }
            guard convert.terminationStatus == 0 else { throw SpeakerError("audio_encoding_failed") }
            return try Data(contentsOf: target)
        } catch { throw SpeakerError("audio_encoding_failed") }
    }

    // MARK: 요청

    private struct Request {
        enum Action: String { case status, play, releasePaused = "release_paused" }

        let action: Action
        let expires: TimeInterval
        let audio: Data

        init(_ client: Client) throws {
            guard let line = client.line(max: SpeakerRelay.maxHeader),
                  let head = try? JSONSerialization.jsonObject(with: line) as? [String: Any] else { throw SpeakerError("invalid_request") }
            guard let action = (head["action"] as? String).flatMap(Action.init(rawValue:)) else { throw SpeakerError("unknown_action") }
            self.action = action
            let timeout = head["timeout"] as? Double ?? 60
            guard timeout > 0, timeout <= SpeakerRelay.maxTimeout else { throw SpeakerError("invalid_timeout") }
            expires = ProcessInfo.processInfo.systemUptime + timeout
            guard action == .play else { audio = Data(); return }
            guard let size = head["bytes"] as? Int, SpeakerRelay.audioBytes.contains(size), let data = client.bytes(size),
                  data.prefix(4) == Data("RIFF".utf8), data.dropFirst(8).prefix(4) == Data("WAVE".utf8) else {
                throw SpeakerError("invalid_audio")
            }
            audio = data
        }
    }

    /// 붙은 프로그램 하나. 놓이면 소켓이 닫힌다.
    private final class Client {
        private let fd: Int32
        private var pending = Data()

        init(_ fd: Int32) {
            self.fd = fd
            var wait = timeval(tv_sec: 3, tv_usec: 0)
            setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &wait, socklen_t(MemoryLayout<timeval>.size))
            setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &wait, socklen_t(MemoryLayout<timeval>.size))
            _ = fcntl(fd, F_SETFD, FD_CLOEXEC)
        }

        deinit { Darwin.close(fd) }

        var sameUser: Bool {
            var user = uid_t(), group = gid_t()
            return getpeereid(fd, &user, &group) == 0 && user == getuid()
        }

        /// 부른 쪽이 이미 끊었는지.
        var gone: Bool {
            var byte: UInt8 = 0
            return recv(fd, &byte, 1, MSG_PEEK | MSG_DONTWAIT) == 0
        }

        private func more() -> Bool {
            var buffer = [UInt8](repeating: 0, count: 65_536)
            let n = recv(fd, &buffer, buffer.count, 0)
            guard n > 0 else { return false }
            pending.append(contentsOf: buffer[0..<n])
            return true
        }

        func line(max: Int) -> Data? {
            while true {
                if let end = pending.firstIndex(of: 0x0a) {
                    guard end - pending.startIndex <= max else { return nil }
                    let line = Data(pending[..<end])
                    pending = Data(pending[(end + 1)...])
                    return line
                }
                guard pending.count <= max, more() else { return nil }
            }
        }

        func bytes(_ count: Int) -> Data? {
            while pending.count < count { guard more() else { return nil } }
            defer { pending = Data(pending.dropFirst(count)) }
            return Data(pending.prefix(count))
        }

        /// 소리를 보내는 도중에 거절했을 때, 남은 바이트를 받아 버린다. 바로 닫으면 부른 쪽이 거절 이유를 못 읽는다.
        func drain() {
            shutdown(fd, SHUT_WR)
            var left = SpeakerRelay.audioBytes.upperBound
            while left > 0 {
                pending = Data()
                guard more() else { return }
                left -= pending.count
            }
        }

        func reply(_ body: [String: Any]) {
            guard var data = try? JSONSerialization.data(withJSONObject: body, options: [.sortedKeys]) else { return }
            data.append(0x0a)
            data.withUnsafeBytes { raw in
                var sent = 0
                while sent < raw.count {
                    let n = Darwin.send(fd, raw.baseAddress! + sent, raw.count - sent, 0)
                    if n <= 0 { return }
                    sent += n
                }
            }
        }
    }
}
