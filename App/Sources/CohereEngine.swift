import Foundation
import Darwin

/// Local Cohere Transcribe 2 Nano server. Same contract as the Windows engine:
/// prepare, transcribe, cancel. Silence is rejected by PCM energy before the server starts.
enum CohereSpeech {
    /// Floor 15 sits under the quietest of 200 bench clips (RMS 31.4) and above digital silence.
    static let rmsFloor: Double = 15.0
    static func rmsIsSpeech(_ rms: Double) -> Bool {
        rms >= rmsFloor // SPEECH_RMS_FLOOR
    }
    /// llama-server b13355 returns 200 through 34s and 400 from 36s. Pieces stay at or under 30s.
    static let chunkSeconds: Double = 30.0
    static let cutTailSeconds: Double = 10.0
    static let quietWindowSeconds: Double = 0.02

    struct WAVPCM {
        var channels: Int
        var sampleWidth: Int
        var rate: Int
        var frames: Int
        var payload: Data
    }

    static func readWAV(_ url: URL) -> WAVPCM? {
        guard let data = try? Data(contentsOf: url), data.count >= 44 else { return nil }
        guard data.starts(with: [0x52, 0x49, 0x46, 0x46]), // RIFF
              data[8...11].elementsEqual([0x57, 0x41, 0x56, 0x45]) else { return nil } // WAVE
        var offset = 12
        var channels = 0
        var sampleWidth = 0
        var rate = 0
        var payload = Data()
        var sawFmt = false
        var sawData = false
        while offset + 8 <= data.count {
            let chunkID = data[offset..<(offset + 4)]
            let chunkSize = Int(le32(data, offset + 4))
            offset += 8
            if chunkSize < 0 || offset + chunkSize > data.count { return nil }
            if chunkID.elementsEqual([0x66, 0x6D, 0x74, 0x20]) { // fmt
                guard chunkSize >= 16 else { return nil }
                let format = le16(data, offset)
                channels = Int(le16(data, offset + 2))
                rate = Int(le32(data, offset + 4))
                let bits = Int(le16(data, offset + 14))
                guard (format == 1 || format == 65534), bits == 16 else { return nil }
                sampleWidth = 2
                sawFmt = true
            } else if chunkID.elementsEqual([0x64, 0x61, 0x74, 0x61]) { // data
                payload = data.subdata(in: offset..<(offset + chunkSize))
                sawData = true
            }
            offset += chunkSize + (chunkSize & 1)
        }
        guard sawFmt, sawData, channels > 0, sampleWidth == 2, rate > 0 else { return nil }
        let frameWidth = channels * sampleWidth
        let frames = payload.count / frameWidth
        return WAVPCM(channels: channels, sampleWidth: sampleWidth, rate: rate, frames: frames, payload: payload)
    }

    static func writeWAV(_ url: URL, wav: WAVPCM, payload: Data) throws {
        var out = Data()
        let dataSize = payload.count
        let fmtSize = 16
        let riffSize = 4 + (8 + fmtSize) + (8 + dataSize)
        out.append(contentsOf: [0x52, 0x49, 0x46, 0x46])
        append32(&out, UInt32(riffSize))
        out.append(contentsOf: [0x57, 0x41, 0x56, 0x45, 0x66, 0x6D, 0x74, 0x20])
        append32(&out, UInt32(fmtSize))
        append16(&out, 1)
        append16(&out, UInt16(wav.channels))
        append32(&out, UInt32(wav.rate))
        let byteRate = wav.rate * wav.channels * wav.sampleWidth
        append32(&out, UInt32(byteRate))
        append16(&out, UInt16(wav.channels * wav.sampleWidth))
        append16(&out, 16)
        out.append(contentsOf: [0x64, 0x61, 0x74, 0x61])
        append32(&out, UInt32(dataSize))
        out.append(payload)
        try out.write(to: url)
    }

    /// True when the clip is loud enough to transcribe. Unreadable audio is left to the caller.
    static func speechPresent(_ wav: URL) -> Bool {
        guard let audio = readWAV(wav) else { return true }
        if audio.sampleWidth != 2 || audio.frames <= 0 { return true }
        var total: Int64 = 0
        var count = 0
        var pending = audio.frames
        var cursor = 0
        let window = max(1, audio.rate)
        let frameWidth = audio.channels * audio.sampleWidth
        while pending > 0 {
            let take = min(window, pending)
            let start = cursor * frameWidth
            let end = start + take * frameWidth
            let slice = audio.payload.subdata(in: start..<min(end, audio.payload.count))
            let (squares, got) = sumSquaresPCM16LE(slice, channels: audio.channels)
            pending -= take
            cursor += take
            if got <= 0 { continue }
            count += got
            total += squares
            if rmsIsSpeech(sqrt(Double(total) / Double(count))) { return true }
        }
        if count == 0 { return false }
        return rmsIsSpeech(sqrt(Double(total) / Double(count)))
    }

    static func frameLevels(_ wav: WAVPCM) -> [Int16]? {
        guard wav.sampleWidth == 2, wav.frames > 0, wav.channels > 0 else { return nil }
        let frameWidth = wav.channels * 2
        guard wav.payload.count >= wav.frames * frameWidth else { return nil }
        var samples = [Int16](repeating: 0, count: wav.frames * wav.channels)
        wav.payload.withUnsafeBytes { raw in
            let src = raw.bindMemory(to: UInt8.self)
            for i in 0..<samples.count {
                let lo = UInt16(src[i * 2])
                let hi = UInt16(src[i * 2 + 1])
                samples[i] = Int16(bitPattern: lo | (hi << 8))
            }
        }
        if wav.channels == 1 { return samples }
        var mono = [Int16](repeating: 0, count: wav.frames)
        for frame in 0..<wav.frames {
            var acc = 0
            let base = frame * wav.channels
            for channel in 0..<wav.channels {
                acc += Int(samples[base + channel])
            }
            mono[frame] = Int16(acc / wav.channels)
        }
        return mono
    }

    static func planChunkBounds(samples: [Int16], rate: Int) -> [(Int, Int)] {
        let count = samples.count
        if count <= 0 { return [] }
        if rate <= 0 { return [(0, count)] }
        let limit = Int(chunkSeconds * Double(rate))
        var tail = Int(cutTailSeconds * Double(rate))
        if limit < 1 || count <= limit { return [(0, count)] }
        if tail < 1 || tail >= limit { tail = max(1, limit / 3) }
        var bounds = [0]
        var pos = 0
        while count - pos > limit {
            let windowEnd = pos + limit
            let searchStart = max(pos + 1, windowEnd - tail)
            var cut = quietestCut(samples: samples, searchStart: searchStart, searchEnd: windowEnd, rate: rate)
            if cut <= pos || cut > windowEnd { cut = windowEnd }
            bounds.append(cut)
            pos = cut
        }
        bounds.append(count)
        return zip(bounds, bounds.dropFirst()).map { ($0, $1) }
    }

    static func hardBounds(nframes: Int, rate: Int) -> [(Int, Int)] {
        if nframes <= 0 { return [] }
        let limit = rate > 0 ? Int(chunkSeconds * Double(rate)) : nframes
        if limit < 1 || nframes <= limit { return [(0, nframes)] }
        var bounds: [(Int, Int)] = []
        var pos = 0
        while pos < nframes {
            let end = min(nframes, pos + limit)
            bounds.append((pos, end))
            pos = end
        }
        return bounds
    }

    static func joinTranscripts(_ parts: [String]) -> String {
        parts.map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty }.joined(separator: " ")
    }

    private static func quietestCut(samples: [Int16], searchStart: Int, searchEnd: Int, rate: Int) -> Int {
        let window = max(1, Int(quietWindowSeconds * Double(rate)))
        if searchEnd - searchStart <= 1 { return max(searchStart, searchEnd - 1) }
        var lastStart = searchEnd - window
        if lastStart < searchStart { lastStart = searchStart }
        let hop = max(1, window / 2)
        var bestAt = searchStart
        var bestScore: Int64?
        var pos = searchStart
        while pos <= lastStart {
            let end = min(searchEnd, pos + window)
            var score: Int64 = 0
            for index in pos..<end {
                let value = Int64(samples[index])
                score += value * value
            }
            if bestScore == nil || score <= bestScore! {
                bestScore = score
                bestAt = pos
            }
            if pos == lastStart { break }
            pos = min(lastStart, pos + hop)
        }
        return bestAt
    }

    private static func sumSquaresPCM16LE(_ raw: Data, channels: Int) -> (Int64, Int) {
        let width = max(1, channels) * 2
        let frames = raw.count / width
        if frames <= 0 { return (0, 0) }
        var total: Int64 = 0
        raw.withUnsafeBytes { buf in
            let bytes = buf.bindMemory(to: UInt8.self)
            for frame in 0..<frames {
                var acc = 0
                let base = frame * width
                for channel in 0..<max(1, channels) {
                    let lo = UInt16(bytes[base + channel * 2])
                    let hi = UInt16(bytes[base + channel * 2 + 1])
                    acc += Int(Int16(bitPattern: lo | (hi << 8)))
                }
                let sample = Int64(channels > 1 ? acc / channels : acc)
                total += sample * sample
            }
        }
        return (total, frames)
    }

    private static func le16(_ data: Data, _ offset: Int) -> UInt16 {
        UInt16(data[offset]) | (UInt16(data[offset + 1]) << 8)
    }

    private static func le32(_ data: Data, _ offset: Int) -> UInt32 {
        UInt32(data[offset]) | (UInt32(data[offset + 1]) << 8) | (UInt32(data[offset + 2]) << 16) | (UInt32(data[offset + 3]) << 24)
    }

    private static func append16(_ data: inout Data, _ value: UInt16) {
        data.append(UInt8(value & 0xFF))
        data.append(UInt8(value >> 8))
    }

    private static func append32(_ data: inout Data, _ value: UInt32) {
        data.append(UInt8(value & 0xFF))
        data.append(UInt8((value >> 8) & 0xFF))
        data.append(UInt8((value >> 16) & 0xFF))
        data.append(UInt8((value >> 24) & 0xFF))
    }
}

enum CohereError: Error {
    case cancelled
    case startFailed
    case healthFailed
    case httpError
    case badResponse
    case timeout
    case failed

    var reason: String {
        switch self {
        case .cancelled: return "cancelled"
        case .startFailed: return "start-failed"
        case .healthFailed: return "health-failed"
        case .httpError: return "http-error"
        case .badResponse: return "bad-response"
        case .timeout: return "timeout"
        case .failed: return "cohere-failed"
        }
    }
}

final class CohereEngine: @unchecked Sendable {
    let binary: URL
    let textModel: URL
    let audioModel: URL
    let timeout: TimeInterval
    let idleTimeout: TimeInterval
    var argvBuilder: ((Int, String) -> [String])?
    private(set) var lastReason = "ok"
    private(set) var lastChunks = 0
    private let lock = NSLock()
    private var proc: Process?
    private var watch: Process?
    private var port = 0
    private var apiKey = ""
    private var cancelFlag = false
    private var idleWork: DispatchWorkItem?
    private var idleGeneration: UInt64 = 0
    private let session: URLSession

    init(binary: URL, textModel: URL, audioModel: URL, timeout: TimeInterval = 60, idleTimeout: TimeInterval = 90) {
        self.binary = binary
        self.textModel = textModel
        self.audioModel = audioModel
        self.timeout = timeout
        self.idleTimeout = idleTimeout
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = timeout
        config.timeoutIntervalForResource = timeout
        config.httpShouldSetCookies = false
        self.session = URLSession(configuration: config)
    }

    deinit {
        stop()
    }

    func argv(port: Int, apiKey: String) -> [String] {
        if let argvBuilder { return argvBuilder(port, apiKey) }
        return [
            binary.path,
            "-m", textModel.path,
            "--mmproj", audioModel.path,
            "--host", "127.0.0.1",
            "--port", String(port),
            "--no-webui",
            "-t", "4",
            "--api-key", apiKey,
        ]
    }

    func cancel() {
        lock.lock()
        cancelFlag = true
        lock.unlock()
        stop()
    }

    func prepare() {
        lock.lock()
        cancelFlag = false
        lock.unlock()
        do {
            try ready()
            armIdle()
        } catch {
            stop()
        }
    }

    func transcribe(wav: URL, timeout: TimeInterval? = nil) throws -> String {
        let budget = timeout ?? self.timeout
        lock.lock()
        idleWork?.cancel()
        idleGeneration &+= 1
        cancelFlag = false
        lastChunks = 0
        lock.unlock()
        var temps: [URL] = []
        defer {
            for url in temps { try? FileManager.default.removeItem(at: url) }
        }
        do {
            let pieces = try speechPieces(wav: wav, temps: &temps)
            if pieces.isEmpty {
                lastChunks = 0
                lastReason = "no-speech"
                armIdle()
                return ""
            }
            try ready()
            var parts: [String] = []
            for piece in pieces {
                if isCancelled() { throw CohereError.cancelled }
                parts.append(try post(wav: piece, timeout: budget))
                lastChunks += 1
            }
            lastReason = "ok"
            armIdle()
            return CohereSpeech.joinTranscripts(parts)
        } catch let error as CohereError {
            stop()
            throw error
        } catch {
            stop()
            throw CohereError.failed
        }
    }

    private func speechPieces(wav: URL, temps: inout [URL]) throws -> [URL] {
        guard let audio = CohereSpeech.readWAV(wav) else {
            if !CohereSpeech.speechPresent(wav) { return [] }
            return [wav]
        }
        let levels = CohereSpeech.frameLevels(audio)
        let bounds = levels.map { CohereSpeech.planChunkBounds(samples: $0, rate: audio.rate) }
            ?? CohereSpeech.hardBounds(nframes: audio.frames, rate: audio.rate)
        if bounds.isEmpty || audio.sampleWidth <= 0 || audio.channels <= 0 {
            if !CohereSpeech.speechPresent(wav) { return [] }
            return [wav]
        }
        if bounds.count == 1 && bounds[0] == (0, audio.frames) {
            if !CohereSpeech.speechPresent(wav) { return [] }
            return [wav]
        }
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("ipta-cohere-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        temps.append(folder)
        let frameWidth = audio.sampleWidth * audio.channels
        var pieces: [URL] = []
        for (index, bound) in bounds.enumerated() {
            if isCancelled() { throw CohereError.cancelled }
            let start = bound.0 * frameWidth
            let end = bound.1 * frameWidth
            let payload = audio.payload.subdata(in: start..<min(end, audio.payload.count))
            let path = folder.appendingPathComponent("\(index).wav")
            try CohereSpeech.writeWAV(path, wav: audio, payload: payload)
            temps.append(path)
            if !CohereSpeech.speechPresent(path) { continue }
            pieces.append(path)
        }
        return pieces
    }

    private func ready() throws {
        if isCancelled() { throw CohereError.cancelled }
        if let proc, proc.isRunning { return }
        stop()
        let port = freePort()
        let apiKey = randomKey()
        var args = argv(port: port, apiKey: apiKey)
        let launch = args.removeFirst()
        let process = Process()
        process.executableURL = URL(fileURLWithPath: launch)
        process.arguments = args
        process.currentDirectoryURL = binary.deletingLastPathComponent()
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        do {
            try process.run()
        } catch {
            throw CohereError.startFailed
        }
        lock.lock()
        proc = process
        self.port = port
        self.apiKey = apiKey
        lock.unlock()
        armParentWatchdog(serverPID: process.processIdentifier) // IPTA_ORPHAN_WATCHDOG
        if isCancelled() { throw CohereError.cancelled }
        let deadline = Date().addingTimeInterval(30)
        while Date() < deadline {
            if isCancelled() { throw CohereError.cancelled }
            if !process.isRunning { throw CohereError.startFailed }
            if health() { return }
            Thread.sleep(forTimeInterval: 0.2)
        }
        throw CohereError.healthFailed
    }

    private func health() -> Bool {
        guard let url = URL(string: "http://127.0.0.1:\(port)/health") else { return false }
        var req = URLRequest(url: url, timeoutInterval: 0.5)
        if !apiKey.isEmpty { req.setValue("Bearer \(apiKey)", forHTTPHeaderField: "Authorization") }
        let sem = DispatchSemaphore(value: 0)
        var ok = false
        let task = session.dataTask(with: req) { _, response, _ in
            ok = (response as? HTTPURLResponse)?.statusCode == 200
            sem.signal()
        }
        task.resume()
        _ = sem.wait(timeout: .now() + 1)
        return ok
    }

    private func post(wav: URL, timeout: TimeInterval) throws -> String {
        let payload = try Data(contentsOf: wav)
        let boundary = "ipta" + UUID().uuidString.replacingOccurrences(of: "-", with: "")
        var body = Data()
        func field(_ name: String, _ value: String) {
            body.append("--\(boundary)\r\nContent-Disposition: form-data; name=\"\(name)\"\r\n\r\n\(value)\r\n".data(using: .utf8)!)
        }
        field("language", "ko")
        field("response_format", "json")
        body.append("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"audio.wav\"\r\nContent-Type: audio/wav\r\n\r\n".data(using: .utf8)!)
        body.append(payload)
        body.append("\r\n--\(boundary)--\r\n".data(using: .utf8)!)
        guard let url = URL(string: "http://127.0.0.1:\(port)/v1/audio/transcriptions") else { throw CohereError.httpError }
        var req = URLRequest(url: url, timeoutInterval: timeout)
        req.httpMethod = "POST"
        req.setValue("Bearer \(apiKey)", forHTTPHeaderField: "Authorization")
        req.setValue("multipart/form-data; boundary=\(boundary)", forHTTPHeaderField: "Content-Type")
        req.httpBody = body
        let sem = DispatchSemaphore(value: 0)
        var data: Data?
        var response: URLResponse?
        var failed: Error?
        let task = session.dataTask(with: req) { body, resp, error in
            data = body
            response = resp
            failed = error
            sem.signal()
        }
        task.resume()
        let wait = sem.wait(timeout: .now() + timeout + 1)
        if isCancelled() {
            task.cancel()
            throw CohereError.cancelled
        }
        if wait == .timedOut {
            task.cancel()
            throw CohereError.timeout
        }
        if failed != nil { throw CohereError.httpError }
        let status = (response as? HTTPURLResponse)?.statusCode ?? 0
        guard status == 200, let data, data.count <= 1_000_000 else {
            throw status == 200 ? CohereError.badResponse : CohereError.httpError
        }
        guard let parsed = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let text = parsed["text"] as? String else {
            throw CohereError.badResponse
        }
        return text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    private func armIdle() {
        lock.lock()
        idleWork?.cancel()
        idleGeneration &+= 1
        let generation = idleGeneration
        let work = DispatchWorkItem { [weak self] in
            guard let self else { return }
            self.lock.lock()
            let current = self.idleGeneration
            self.lock.unlock()
            if generation == current { self.stop() }
        }
        idleWork = work
        lock.unlock()
        DispatchQueue.global().asyncAfter(deadline: .now() + idleTimeout, execute: work)
    }

    private func stop() {
        lock.lock()
        idleGeneration &+= 1
        idleWork?.cancel()
        idleWork = nil
        let process = proc
        proc = nil
        apiKey = ""
        lock.unlock()
        if let process, process.isRunning {
            process.terminate()
            process.waitUntilExit()
        }
        stopParentWatchdog()
    }

    /// Parent died (Dock quit, crash, kill -9): /bin/sh sees the app pid gone and kills the server.
    private func armParentWatchdog(serverPID: Int32) {
        stopParentWatchdog()
        let parentPID = ProcessInfo.processInfo.processIdentifier
        let script = """
        parent=\(parentPID)
        child=\(serverPID)
        while kill -0 "$parent" >/dev/null 2>&1; do
          kill -0 "$child" >/dev/null 2>&1 || exit 0
          sleep 0.2
        done
        kill "$child" >/dev/null 2>&1 || true
        """
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/bin/sh")
        proc.arguments = ["-c", script]
        proc.standardInput = FileHandle.nullDevice
        proc.standardOutput = FileHandle.nullDevice
        proc.standardError = FileHandle.nullDevice
        do {
            try proc.run()
            lock.lock()
            watch = proc
            lock.unlock()
        } catch {
            // Normal stop() still terminates the server if the watchdog cannot start.
        }
    }

    private func stopParentWatchdog() {
        lock.lock()
        let proc = watch
        watch = nil
        lock.unlock()
        if let proc, proc.isRunning {
            proc.terminate()
            proc.waitUntilExit()
        }
    }

    private func isCancelled() -> Bool {
        lock.lock(); defer { lock.unlock() }
        return cancelFlag
    }

    private func freePort() -> Int {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { return 18080 }
        defer { close(fd) }
        var addr = sockaddr_in()
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = 0
        addr.sin_addr = in_addr(s_addr: inet_addr("127.0.0.1"))
        let bindOK = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard bindOK == 0 else { return 18080 }
        var len = socklen_t(MemoryLayout<sockaddr_in>.size)
        let nameOK = withUnsafeMutablePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                getsockname(fd, $0, &len)
            }
        }
        guard nameOK == 0 else { return 18080 }
        return Int(UInt16(bigEndian: addr.sin_port))
    }

    private func randomKey() -> String {
        UUID().uuidString.replacingOccurrences(of: "-", with: "") + UUID().uuidString.replacingOccurrences(of: "-", with: "")
    }
}
