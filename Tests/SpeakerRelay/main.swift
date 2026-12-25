import Foundation

// 시험용 껍데기. 앱과 같은 소스를 앱 화면 없이 돌린다.
// 사용: harness serve <폴더> <이름> [주소]  |  harness checks  |  harness find <이름>
// find 는 같은 네트워크에서 이름을 찾기만 하고 스피커에 붙지 않는다. 자동 검사에는 쓰지 않는다.
func malgyeolLog(_ message: String) {
    FileHandle.standardError.write(Data((message + "\n").utf8))
}

func check(_ name: String, _ ok: Bool) {
    print("\(ok ? "PASS" : "FAIL") \(name)")
    if !ok { exit(1) }
}

/// 설정 파일을 만들지 않는 설정.
final class Settings: UserDefaults {
    private let values: [String: String]
    init(_ values: [String: String]) {
        self.values = values
        super.init(suiteName: nil)!
    }
    override func string(forKey key: String) -> String? { values[key] }
}

func runChecks() {
    let long = String(repeating: "가", count: 700)
    for payload in ["{}", "{\"type\":\"PING\"}", long] {
        let message = CastMessage(source: "a", destination: "receiver-0", namespace: "urn:x", payload: payload)
        let wire = message.encoded()
        let size = wire.prefix(4).reduce(0) { $0 << 8 | Int($1) }
        check("메시지 길이 칸 \(payload.count)", size == wire.count - 4)
        check("메시지 왕복 \(payload.count)", CastMessage.decode(Data(wire.dropFirst(4))) == message)
    }
    let good = CastMessage(source: "a", destination: "b", namespace: "c", payload: "d").encoded().dropFirst(4)
    for cut in 1..<good.count { _ = CastMessage.decode(Data(good.prefix(cut))) }
    check("잘린 메시지는 죽지 않고 버림", CastMessage.decode(Data(good.prefix(good.count - 1))) == nil)
    check("거짓 길이", CastMessage.decode(Data([0x12, 0xff, 0xff, 0xff, 0xff, 0x7f, 0x61])) == nil)
    check("끝없는 숫자", CastMessage.decode(Data(repeating: 0xff, count: 40)) == nil)

    func status(_ apps: Any?) -> [String: Any] {
        var inner: [String: Any] = ["volume": ["level": 0.5]]
        if let apps { inner["applications"] = apps }
        return ["type": "RECEIVER_STATUS", "status": inner]
    }
    let media: [[String: Any]] = [["name": ReceiverState.mediaNamespace]]
    check("앱 없음 = 쉬는 중", ReceiverState.parse(status(nil)) == .idle)
    check("빈 목록 = 쉬는 중", ReceiverState.parse(status([[String: Any]]())) == .idle)
    check("대기 화면 = 쉬는 중", ReceiverState.parse(status([["appId": ReceiverState.idleScreen]])) == .idle)
    check("앱 둘", ReceiverState.parse(status([["appId": "A"], ["appId": "B"]])) == .several)
    check("앱 하나", ReceiverState.parse(status([["appId": "A", "displayName": "음악", "sessionId": "s", "transportId": "t", "namespaces": media]]))
        == .app(id: "A", session: "s", transport: "t", media: true, title: "음악"))
    check("모르는 답", ReceiverState.parse(["type": "RECEIVER_STATUS"]) == nil)
    check("목록이 아닌 답", ReceiverState.parse(status("x")) == nil)

    check("주소 없음", (try? SpeakerRelay.endpoint(nil)) == .some(nil))
    check("주소 기본 포트", (try? SpeakerRelay.endpoint("192.0.2.7")) == .hostPort(host: "192.0.2.7", port: 8009))
    check("주소와 포트", (try? SpeakerRelay.endpoint(" 192.0.2.7:9000 ")) == .hostPort(host: "192.0.2.7", port: 9000))
    for bad in ["speaker.local", "192.0.2.7:0", "192.0.2.7:x", "192.0.2.7:1:2", ":8009"] {
        check("잘못된 주소 \(bad)", (try? SpeakerRelay.endpoint(bad)) == nil)
    }

    // 꺼져 있으면 폴더 경로조차 묻지 않는다.
    var asked = false
    func folder() -> URL { asked = true; return URL(fileURLWithPath: "/nonexistent") }
    check("설정 없음 = 꺼짐", SpeakerRelay.startIfConfigured(defaults: Settings([:]), directory: folder()) == nil)
    check("빈 이름 = 꺼짐", SpeakerRelay.startIfConfigured(defaults: Settings([SpeakerRelay.nameKey: "  "]), directory: folder()) == nil)
    check("주소만 있음 = 꺼짐", SpeakerRelay.startIfConfigured(defaults: Settings([SpeakerRelay.addressKey: "127.0.0.1"]), directory: folder()) == nil)
    check("꺼짐 = 폴더도 만들지 않음", !asked)
}

let args = CommandLine.arguments
if args.count >= 4, args[1] == "serve" {
    if let limit = ProcessInfo.processInfo.environment["PLAY_LIMIT"].flatMap(Double.init) { CastLink.playLimit = limit }
    var values = [SpeakerRelay.nameKey: args[3]]
    if args.count > 4 { values[SpeakerRelay.addressKey] = args[4] }
    let relay = SpeakerRelay.startIfConfigured(defaults: Settings(values), directory: URL(fileURLWithPath: args[2]))
    guard relay != nil else { exit(3) }
    print("ready")
    fflush(stdout)
    withExtendedLifetime(relay) { dispatchMain() }
} else if args.count == 3, args[1] == "find" {
    let began = Date()
    do {
        let found = try SpeakerFinder.find(name: args[2], timeout: 8)
        print("found \(found) \(Int(Date().timeIntervalSince(began) * 1000))ms")
    } catch { print("not found: \(SpeakerRelay.code(of: error))") }
} else {
    runChecks()
}
