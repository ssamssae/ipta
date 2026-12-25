import Foundation
import Network
import Security

/// 부른 쪽에 그대로 돌려주는 짧은 오류 이름. 기기 주소나 응답 원문은 담지 않는다.
struct SpeakerError: Error, Equatable {
    let code: String
    init(_ code: String) { self.code = code }
}

/// 구글 캐스트 메시지 한 건. 종류가 하나뿐이라 프로토콜 버퍼 라이브러리 없이 필요한 칸만 읽고 쓴다.
struct CastMessage: Equatable {
    static let maxBody = 65_536

    var source: String
    var destination: String
    var namespace: String
    var payload: String

    /// 4바이트 길이 + 본문. 칸 번호: 1 버전, 2 보낸 곳, 3 받는 곳, 4 이름공간, 5 본문 종류(0 = 글), 6 글.
    func encoded() -> Data {
        var body = Data([0x08, 0x00])
        func text(_ field: UInt8, _ value: String) {
            let bytes = Data(value.utf8)
            body.append(field << 3 | 2)
            var n = bytes.count
            while n > 0x7f { body.append(UInt8(n & 0x7f) | 0x80); n >>= 7 }
            body.append(UInt8(n))
            body.append(bytes)
        }
        text(2, source)
        text(3, destination)
        text(4, namespace)
        body.append(contentsOf: [0x28, 0x00])
        text(6, payload)
        let n = UInt32(body.count)
        return Data([UInt8(n >> 24 & 0xff), UInt8(n >> 16 & 0xff), UInt8(n >> 8 & 0xff), UInt8(n & 0xff)]) + body
    }

    /// 길이 4바이트를 뗀 본문을 읽는다. 깨졌거나 글이 아닌 메시지는 nil.
    static func decode(_ body: Data) -> CastMessage? {
        let bytes = [UInt8](body)
        var at = 0
        func varint() -> Int? {
            var value = 0, shift = 0
            while at < bytes.count, shift < 63 {
                let b = bytes[at]
                at += 1
                value |= Int(b & 0x7f) << shift
                if b & 0x80 == 0 { return value }
                shift += 7
            }
            return nil
        }
        var texts: [Int: String] = [:]
        while at < bytes.count {
            guard let key = varint() else { return nil }
            switch key & 7 {
            case 0:
                guard varint() != nil else { return nil }
            case 2:
                guard let n = varint(), n >= 0, n <= bytes.count - at else { return nil }
                if key >> 3 != 7 { texts[key >> 3] = String(decoding: bytes[at..<(at + n)], as: UTF8.self) }
                at += n
            default:
                return nil
            }
        }
        guard let source = texts[2], let destination = texts[3], let namespace = texts[4], let payload = texts[6] else { return nil }
        return CastMessage(source: source, destination: destination, namespace: namespace, payload: payload)
    }
}

/// 스피커에서 지금 돌고 있는 앱.
enum ReceiverState: Equatable {
    case idle
    case app(id: String, session: String, transport: String, media: Bool, title: String)
    case several

    static let idleScreen = "E8C28D3C"
    static let player = "CC1AD845"  // 구글 기본 재생기
    static let mediaNamespace = "urn:x-cast:com.google.cast.media"

    static func parse(_ message: [String: Any]) -> ReceiverState? {
        guard message["type"] as? String == "RECEIVER_STATUS", let status = message["status"] as? [String: Any] else { return nil }
        guard let raw = status["applications"] else { return .idle }
        guard let apps = raw as? [[String: Any]] else { return nil }
        guard let app = apps.first else { return .idle }
        guard apps.count == 1 else { return .several }
        let id = app["appId"] as? String ?? ""
        if id == idleScreen { return .idle }
        let names = (app["namespaces"] as? [[String: Any]] ?? []).compactMap { $0["name"] as? String }
        return .app(
            id: id,
            session: app["sessionId"] as? String ?? "",
            transport: app["transportId"] as? String ?? "",
            media: names.contains(mediaNamespace),
            title: String((app["displayName"] as? String ?? id).prefix(40))
        )
    }
}

/// 이름으로 스피커를 찾는다. 찾는 동안에만 로컬 네트워크를 둘러본다.
enum SpeakerFinder {
    static let service = "_googlecast._tcp"
    private static let policyDenied: DNSServiceErrorType = -65570

    static func find(name: String, timeout: TimeInterval) throws -> NWEndpoint {
        let browser = NWBrowser(for: .bonjourWithTXTRecord(type: service, domain: nil), using: NWParameters())
        let done = DispatchSemaphore(value: 0)
        let lock = NSLock()
        var found: NWEndpoint?
        var denied = false
        browser.browseResultsChangedHandler = { results, _ in
            let match = results.first {
                if case .bonjour(let txt) = $0.metadata { return txt["fn"] == name }
                return false
            }
            guard let match else { return }
            lock.withLock { found = match.endpoint }
            done.signal()
        }
        browser.stateUpdateHandler = { state in
            switch state {
            case .waiting(.dns(policyDenied)), .failed(.dns(policyDenied)):
                lock.withLock { denied = true }
            default:
                break
            }
        }
        browser.start(queue: DispatchQueue(label: "app.ipta.speaker.find"))
        _ = done.wait(timeout: .now() + timeout)
        browser.cancel()
        return try lock.withLock {
            if let found { return found }
            throw SpeakerError(denied ? "local_network_denied" : "speaker_not_found")
        }
    }
}

/// 재생하는 동안에만 여는 아주 작은 파일 서버. 스피커와 이어진 주소에서만 듣고, 추측할 수 없는 이름 하나만 내준다.
final class SpeakerFileHost {
    let url: String
    private let path: String
    private let data: Data
    private let type: String
    private let listener: NWListener
    private let queue = DispatchQueue(label: "app.ipta.speaker.file")
    private let lock = NSLock()
    private var fetched = false

    /// 스피커가 파일을 가져간 적이 있는지.
    var served: Bool { lock.withLock { fetched } }

    init(data: Data, type: String, suffix: String, address: String) throws {
        self.data = data
        self.type = type
        path = "/" + UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased() + suffix
        let parameters = NWParameters.tcp
        parameters.requiredLocalEndpoint = .hostPort(host: NWEndpoint.Host(address), port: .any)
        guard let listener = try? NWListener(using: parameters) else { throw SpeakerError("file_host_unavailable") }
        self.listener = listener
        let ready = DispatchSemaphore(value: 0)
        listener.stateUpdateHandler = { state in
            switch state {
            case .ready, .failed, .cancelled: ready.signal()
            default: break
            }
        }
        // self 를 쓰기 전에 모든 값이 정해져야 해서, 먼저 붙은 연결은 아래에서 다시 받는다.
        let gate = ConnectionGate()
        listener.newConnectionHandler = { gate.accept($0) }
        listener.start(queue: queue)
        _ = ready.wait(timeout: .now() + 3)
        guard case .ready = listener.state, let port = listener.port else {
            listener.cancel()
            throw SpeakerError("file_host_unavailable")
        }
        url = "http://\(address):\(port.rawValue)\(path)"
        gate.open { [weak self] in self?.serve($0) }
    }

    func stop() { listener.cancel() }

    private func serve(_ connection: NWConnection) {
        connection.start(queue: queue)
        read(connection, Data())
    }

    private func read(_ connection: NWConnection, _ head: Data) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 8192) { [weak self] chunk, _, ended, error in
            guard let self, let chunk, error == nil else { return connection.cancel() }
            let head = head + chunk
            if head.range(of: Data("\r\n\r\n".utf8)) != nil { return self.answer(connection, head) }
            if ended || head.count > 8192 { return connection.cancel() }
            self.read(connection, head)
        }
    }

    private func answer(_ connection: NWConnection, _ head: Data) {
        let line = String(decoding: head.prefix { $0 != 0x0d }, as: UTF8.self).split(separator: " ")
        let method = line.first ?? ""
        let known = line.count >= 2 && line[1] == path && (method == "GET" || method == "HEAD")
        var reply = Data((known
            ? "HTTP/1.1 200 OK\r\nContent-Type: \(type)\r\nContent-Length: \(data.count)\r\n"
            : "HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n").utf8)
        reply.append(Data("Connection: close\r\n\r\n".utf8))
        if known, method == "GET" {
            lock.withLock { fetched = true }
            reply.append(data)
        }
        connection.send(content: reply, contentContext: .finalMessage, isComplete: true, completion: .contentProcessed { _ in
            // 스피커가 다 읽고 닫을 시간을 준 뒤 정리한다.
            self.queue.asyncAfter(deadline: .now() + 30) { connection.cancel() }
        })
    }

    private final class ConnectionGate {
        private let lock = NSLock()
        private var early: [NWConnection] = []
        private var handler: ((NWConnection) -> Void)?

        func accept(_ connection: NWConnection) {
            lock.lock()
            guard let handler else { early.append(connection); lock.unlock(); return }
            lock.unlock()
            handler(connection)
        }

        func open(_ handler: @escaping (NWConnection) -> Void) {
            lock.lock()
            self.handler = handler
            let waiting = early
            early = []
            lock.unlock()
            waiting.forEach(handler)
        }
    }
}

/// 스피커 한 대와의 연결. 부르는 쪽은 한 번에 하나씩만 쓴다.
final class CastLink {
    private static let connectionNamespace = "urn:x-cast:com.google.cast.tp.connection"
    private static let heartbeatNamespace = "urn:x-cast:com.google.cast.tp.heartbeat"
    private static let receiverNamespace = "urn:x-cast:com.google.cast.receiver"
    private static let device = "receiver-0"
    private static let sender = "sender-ipta"
    private static let busyStates: Set<String> = ["PLAYING", "PAUSED", "BUFFERING"]
    static var playLimit: TimeInterval = 50  // 시험에서만 줄인다

    private typealias Incoming = (sender: String, body: [String: Any])

    private let connection: NWConnection
    private let queue = DispatchQueue(label: "app.ipta.speaker.link")
    private let changed = NSCondition()
    private var inbox: [Incoming] = []
    private var ready = false
    private var failure: String?
    private var lastHeard = Date()
    private var heartbeat: DispatchSourceTimer?
    private var lastRequest = 0
    private var joined: Set<String> = []

    var isOpen: Bool { changed.withLock { ready && failure == nil } }

    init(to endpoint: NWEndpoint, timeout: TimeInterval) throws {
        let tls = NWProtocolTLS.Options()
        // 캐스트 기기는 공인 인증서가 없다. 구글 앱이 아닌 보내는 쪽은 모두 기기 인증서를 그대로 받는다.
        sec_protocol_options_set_verify_block(tls.securityProtocolOptions, { _, _, done in done(true) }, queue)
        let parameters = NWParameters(tls: tls)
        // 스피커가 되받아 갈 주소를 글로 넘겨야 해서 IPv4 로만 붙는다.
        (parameters.defaultProtocolStack.internetProtocol as? NWProtocolIP.Options)?.version = .v4
        connection = NWConnection(to: endpoint, using: parameters)
        connection.stateUpdateHandler = { [weak self] state in self?.moved(to: state) }
        connection.start(queue: queue)
        let deadline = Date().addingTimeInterval(timeout)
        changed.lock()
        while !ready, failure == nil, changed.wait(until: deadline) {}
        let connected = ready && failure == nil
        let code = failure
        changed.unlock()
        guard connected else {
            let denied = connection.currentPath?.unsatisfiedReason == .localNetworkDenied
            close()
            throw SpeakerError(denied ? "local_network_denied" : code ?? "speaker_unreachable")
        }
        receive()
        send(Self.connectionNamespace, to: Self.device, ["type": "CONNECT"])
        let timer = DispatchSource.makeTimerSource(queue: queue)
        timer.schedule(deadline: .now() + 5, repeating: 5)
        timer.setEventHandler { [weak self] in self?.beat() }
        timer.resume()
        heartbeat = timer
    }

    deinit { close() }

    func close() {
        heartbeat?.cancel()
        heartbeat = nil
        fail("speaker_disconnected")
        connection.cancel()
    }

    // MARK: 연결

    private func moved(to state: NWConnection.State) {
        switch state {
        case .ready:
            changed.withLock { ready = true; changed.broadcast() }
        case .waiting(.posix(.ECONNREFUSED)):
            fail("speaker_unreachable")
        case .failed, .cancelled:
            fail("speaker_disconnected")
        default:
            break
        }
    }

    private func fail(_ code: String) {
        changed.withLock {
            if failure == nil { failure = code }
            changed.broadcast()
        }
    }

    private func beat() {
        if changed.withLock({ Date().timeIntervalSince(lastHeard) > 20 }) {
            fail("speaker_disconnected")
            connection.cancel()
            return
        }
        send(Self.heartbeatNamespace, to: Self.device, ["type": "PING"])
    }

    private func receive() {
        connection.receive(minimumIncompleteLength: 4, maximumLength: 4) { [weak self] head, _, _, _ in
            guard let self else { return }
            guard let head, head.count == 4 else { return self.fail("speaker_disconnected") }
            let size = head.reduce(0) { $0 << 8 | Int($1) }
            guard size > 0, size <= CastMessage.maxBody else {
                self.fail("speaker_disconnected")
                return self.connection.cancel()
            }
            self.connection.receive(minimumIncompleteLength: size, maximumLength: size) { [weak self] body, _, _, _ in
                guard let self else { return }
                guard let body, body.count == size else { return self.fail("speaker_disconnected") }
                self.arrived(body)
                self.receive()
            }
        }
    }

    private func arrived(_ data: Data) {
        guard let message = CastMessage.decode(data),
              let body = try? JSONSerialization.jsonObject(with: Data(message.payload.utf8)) as? [String: Any] else { return }
        let type = body["type"] as? String
        if message.namespace == Self.heartbeatNamespace {
            changed.withLock { lastHeard = Date() }
            if type == "PING" { send(Self.heartbeatNamespace, to: message.source, ["type": "PONG"]) }
            return
        }
        changed.withLock {
            lastHeard = Date()
            if message.namespace == Self.connectionNamespace {
                if type == "CLOSE" { joined.remove(message.source) }
                return
            }
            inbox.append((message.source, body))
            if inbox.count > 256 { inbox.removeFirst() }
            changed.broadcast()
        }
    }

    // MARK: 주고받기

    private func send(_ namespace: String, to destination: String, _ body: [String: Any]) {
        guard let data = try? JSONSerialization.data(withJSONObject: body, options: [.sortedKeys]) else { return }
        let message = CastMessage(source: Self.sender, destination: destination, namespace: namespace,
                                  payload: String(decoding: data, as: UTF8.self))
        connection.send(content: message.encoded(), completion: .contentProcessed { [weak self] error in
            if error != nil { self?.fail("speaker_disconnected") }
        })
    }

    @discardableResult
    private func ask(_ namespace: String, to destination: String, _ body: [String: Any]) -> Int {
        lastRequest += 1
        var body = body
        body["requestId"] = lastRequest
        send(namespace, to: destination, body)
        return lastRequest
    }

    /// 다음 메시지. 시간이 다 되면 nil, 끊겼으면 오류.
    private func next(until deadline: Date) throws -> Incoming? {
        changed.lock()
        defer { changed.unlock() }
        while inbox.isEmpty {
            if let failure { throw SpeakerError(failure) }
            if !changed.wait(until: deadline), inbox.isEmpty {
                if let failure { throw SpeakerError(failure) }
                return nil
            }
        }
        return inbox.removeFirst()
    }

    private func reply(to id: Int, type: String, timeout: TimeInterval) throws -> [String: Any]? {
        let deadline = Date().addingTimeInterval(timeout)
        while let message = try next(until: deadline) {
            if message.body["requestId"] as? Int == id { return message.body["type"] as? String == type ? message.body : nil }
        }
        return nil
    }

    private func join(_ transport: String) {
        guard changed.withLock({ joined.insert(transport).inserted }) else { return }
        send(Self.connectionNamespace, to: transport, ["type": "CONNECT"])
    }

    /// 읽기만 하는 질문이라 한 번 더 물어도 된다. 재생 요청은 절대 이렇게 되풀이하지 않는다.
    private func twice<T>(_ code: String, _ read: () throws -> T?) throws -> T {
        if let value = try read() { return value }
        if let value = try read() { return value }
        throw SpeakerError(code)
    }

    func receiverState(timeout: TimeInterval = 3) throws -> ReceiverState {
        try twice("cast_receiver_status_unavailable") {
            let id = ask(Self.receiverNamespace, to: Self.device, ["type": "GET_STATUS"])
            return try reply(to: id, type: "RECEIVER_STATUS", timeout: timeout).flatMap(ReceiverState.parse)
        }
    }

    private func mediaRows(_ transport: String, timeout: TimeInterval = 3) throws -> [[String: Any]] {
        join(transport)
        return try twice("cast_media_status_unavailable") {
            let id = ask(ReceiverState.mediaNamespace, to: transport, ["type": "GET_STATUS"])
            return try reply(to: id, type: "MEDIA_STATUS", timeout: timeout)?["status"] as? [[String: Any]]
        }
    }

    // MARK: 재생

    /// 남이 틀어 둔 것이 없을 때만 구글 기본 재생기를 준비한다. 멈춰 둔 음악도 남의 것이다.
    private func preparePlayer() throws -> (session: String, transport: String) {
        switch try receiverState() {
        case .several:
            throw SpeakerError("existing_media_preserved")
        case .app(ReceiverState.player, let session, let transport, true, _) where !session.isEmpty && !transport.isEmpty:
            let rows = try mediaRows(transport)
            if rows.count > 1 || rows.contains(where: { Self.busyStates.contains($0["playerState"] as? String ?? "") }) {
                throw SpeakerError("existing_media_preserved")
            }
            return (session, transport)
        case .app:
            throw SpeakerError("existing_media_preserved")
        case .idle:
            break
        }
        let id = ask(Self.receiverNamespace, to: Self.device, ["type": "LAUNCH", "appId": ReceiverState.player])
        let deadline = Date().addingTimeInterval(10)
        while let message = try next(until: deadline) {
            if message.body["type"] as? String == "LAUNCH_ERROR", message.body["requestId"] as? Int == id { break }
            if case .app(ReceiverState.player, let session, let transport, true, _)? = ReceiverState.parse(message.body),
               !session.isEmpty, !transport.isEmpty {
                join(transport)
                return (session, transport)
            }
        }
        throw SpeakerError("cast_launch_failed")
    }

    /// 한 번 재생하고 끝까지 기다린다. 스피커가 파일을 가져가고 「끝까지 재생함」을 알려야 성공이다. 돌려주는 값 = 소리가 나기까지 걸린 초.
    func play(_ audio: Data, type: String, suffix: String) throws -> Double {
        do {
            return try playOnce(audio, type: type, suffix: suffix)
        } catch let error as SpeakerError where error.code == "cast_playback_error" {
            // 스피커가 우리 파일을 못 틀겠다고 분명히 답했을 때만, 새 주소로 한 번 더 한다.
            return try playOnce(audio, type: type, suffix: suffix)
        }
    }

    private func playOnce(_ audio: Data, type: String, suffix: String) throws -> Double {
        let player = try preparePlayer()
        guard case .hostPort(.ipv4(let local), _)? = connection.currentPath?.localEndpoint else {
            throw SpeakerError("file_host_unavailable")
        }
        let address = String("\(local)".prefix { $0 != "%" })
        let host = try SpeakerFileHost(data: audio, type: type, suffix: suffix, address: address)
        defer { host.stop() }
        do {
            return try load(host, type: type, player: player)
        } catch {
            stopOwn(host.url, player: player)
            throw error
        }
    }

    private func load(_ host: SpeakerFileHost, type: String, player: (session: String, transport: String)) throws -> Double {
        let began = Date()
        let limit = began.addingTimeInterval(Self.playLimit)
        let id = ask(ReceiverState.mediaNamespace, to: player.transport, [
            "type": "LOAD", "sessionId": player.session, "autoplay": true, "currentTime": 0,
            "media": ["contentId": host.url, "contentType": type, "streamType": "BUFFERED",
                      "metadata": ["metadataType": 0, "title": "Ipta"]] as [String: Any],
        ])
        var mine: Int?
        var started: Double?
        var poll = began.addingTimeInterval(1)
        while Date() < limit {
            guard let message = try next(until: min(poll, limit)) else {
                // 알림을 놓쳤을 때를 대비해 1초마다 다시 묻는다.
                ask(ReceiverState.mediaNamespace, to: player.transport, ["type": "GET_STATUS"])
                ask(Self.receiverNamespace, to: Self.device, ["type": "GET_STATUS"])
                poll = Date().addingTimeInterval(1)
                continue
            }
            switch message.body["type"] as? String {
            case "LOAD_FAILED", "INVALID_REQUEST", "INVALID_PLAYER_STATE":
                if message.body["requestId"] as? Int == id { throw SpeakerError("cast_playback_error") }
            case "LOAD_CANCELLED":
                if message.body["requestId"] as? Int == id { throw SpeakerError("cast_playback_cancelled") }
            case "RECEIVER_STATUS":
                // 재생 도중 다른 앱이 스피커를 가져갔다. 되찾지 않는다.
                guard let state = ReceiverState.parse(message.body) else { continue }
                if case .app(_, player.session, _, _, _) = state { continue }
                throw SpeakerError("cast_playback_interrupted")
            case "MEDIA_STATUS":
                guard message.sender == player.transport else { continue }
                for row in message.body["status"] as? [[String: Any]] ?? [] {
                    let session = row["mediaSessionId"] as? Int
                    let content = (row["media"] as? [String: Any])?["contentId"] as? String
                    if content == host.url, session != nil { mine = session }
                    // 지난 재생의 뒤늦은 「끝남」을 이번 것으로 세지 않는다.
                    guard let mine, session == mine, content == nil || content == host.url else { continue }
                    switch (row["playerState"] as? String, row["idleReason"] as? String) {
                    case ("PLAYING", _):
                        if started == nil, host.served { started = Date().timeIntervalSince(began) }
                    case ("IDLE", "FINISHED"):
                        guard host.served else { throw SpeakerError("cast_playback_error") }
                        return started ?? Date().timeIntervalSince(began)
                    case ("IDLE", "ERROR"):
                        throw SpeakerError("cast_playback_error")
                    case ("IDLE", "INTERRUPTED"):
                        throw SpeakerError("cast_playback_interrupted")
                    case ("IDLE", "CANCELLED"):
                        throw SpeakerError("cast_playback_cancelled")
                    default:
                        break
                    }
                }
            default:
                break
            }
        }
        throw SpeakerError("cast_playback_timeout")
    }

    /// 아직 우리 소리가 걸려 있다는 것이 확인될 때만 멈춘다. 확인이 안 되면 건드리지 않는다.
    private func stopOwn(_ url: String, player: (session: String, transport: String)) {
        guard isOpen, case .app(_, player.session, player.transport, _, _)? = try? receiverState(timeout: 1),
              let rows = try? mediaRows(player.transport, timeout: 1),
              rows.contains(where: {
                  ($0["media"] as? [String: Any])?["contentId"] as? String == url
                      && Self.busyStates.contains($0["playerState"] as? String ?? "")
              }) else { return }
        ask(Self.receiverNamespace, to: Self.device, ["type": "STOP", "sessionId": player.session])
    }

    // MARK: 멈춘 앱 닫기

    /// 다른 앱 하나가 전부 「일시정지」로 남아 있을 때만 닫는다. 재생 중이거나 확인이 안 되면 그대로 둔다.
    func releasePaused() throws -> (result: String, title: String) {
        let state = try receiverState()
        guard case .app(_, let session, let transport, let media, let title) = state else {
            return (state == .idle ? "idle" : "kept", "")
        }
        guard media, !session.isEmpty, !transport.isEmpty, let rows = try? mediaRows(transport), !rows.isEmpty,
              rows.allSatisfy({ $0["playerState"] as? String == "PAUSED" }) else { return ("kept", title) }
        ask(Self.receiverNamespace, to: Self.device, ["type": "STOP", "sessionId": session])
        for _ in 0..<10 {
            Thread.sleep(forTimeInterval: 0.5)
            if try receiverState() == .idle { break }
        }
        return ("cleared", title)
    }
}
