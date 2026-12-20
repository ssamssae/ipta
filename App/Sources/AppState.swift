import AppKit
import Combine
import SwiftUI

enum AppPhase: String {
    case idle = "대기"
    case requestingMic = "마이크 권한"
    case recording = "녹음 중"
    case transcribing = "받아적는 중"
    case polishing = "다듬는 중"
    case downloading = "준비 파일 받는 중"
    case error = "오류"
}

@MainActor
final class AppState: ObservableObject {
    @Published var phase: AppPhase = .idle
    @Published var statusLine = "버튼을 누르면 받아 적습니다"
    @Published var transcript = ""
    @Published var rawTranscript = ""
    @Published var polishEnabled = true
    /// 녹음하는 동안 맥 출력을 잠시 음소거(기본 꺼짐). 원래 음소거 상태는 끝나면 되돌린다.
    @Published var muteBackgroundAudio = false
    /// 다듬을 때 입력칸의 앞 글(커서 앞 500자)을 참고로 넣는다(기본 켬). 고른 다듬기 공급자에게 받아쓰기와 함께 전달된다.
    @Published var polishUsesContext = true
    private var lockedContextBefore = ""
    /// 마지막으로 결과를 넣으려던 칸. 「다시 넣기」가 쓴다.
    private var lastPasteTarget: LockedTarget?
    /// 30초 넘는 녹음은 말하는 동안 구간을 잘라 미리 받아적는다(기본 켬). 짧은 녹음은 예전과 같다.
    @Published var preTranscribeEnabled = true
    private var segmentTexts: [Int: String] = [:]
    private var segmentCount = 0
    private var segmentInFlight = 0
    private var segmentFailed = false
    private var lastCutElapsed: Double = 0
    private var quietSince: Double?
    private var awaitingSegments: ((String?) -> Void)?
    private let outputMute = OutputMute()
    @Published var polishPlan = PolishPlan.load()
    @Published var polishKeyDraft = ""
    @Published var lastError = ""
    @Published var level: Double = 0
    @Published var elapsed: Double = 0
    @Published var maxSeconds: Double = MalgyeolInfo.maxSeconds
    @Published var micStatus = "확인 전"
    @Published var devices: [AudioInputDevice] = []
    /// 빈 문자열 = 맥 기본 마이크 따르기. 어느 쪽이든 맥 전체 기본 마이크는 바꾸지 않는다.
    @Published var selectedDeviceId = ""
    /// 「기본 입력이 가상 장치라 다른 마이크로 녹음」 같은 안내 한 줄. 비면 알릴 것 없음.
    @Published var micNote = ""
    @Published var systemInputName = ""
    @Published var downloadProgress: Double = 0
    @Published var downloadNote = ""
    @Published var modelReady = false
    @Published var axTrusted = false
    @Published var hotkeyNote = ""
    @Published var recording = false
    @Published var lastPasteNote = ""
    @Published var lockedSummary = ""
    @Published var showSettings = false
    @Published var toggleKey = HotKeySpec.defaultToggle
    @Published var cancelKey = HotKeySpec.defaultCancel
    @Published var capturingHotkey: HotKeyAction?
    @Published var micButton: MicButtonSpec?
    @Published var capturingMicButton = false
    @Published var settingsNotice = ""
    @Published var oauthNote = ""
    @Published var oauthReady = false
    @Published var oauthBlocked = false
    @Published var oauthWatching = false

    @Published var personalization = Personalization()
    @Published var writingApps: [AppToneRule] = []
    private var personalizationReadable = true
    private var recordingPersonalization = Personalization()
    private var recordingBundleID = ""
    private var editingSelection = false
    private let personalizationStore = PersonalizationStore(directory: MalgyeolInfo.supportDir.appendingPathComponent("Personalization"))

    let recorder = Recorder()
    let models = ModelManager()
    let transcriber = Transcriber()
    let polisher = Polisher()
    let paster = Paster()

    private var jobs = JobToken()
    /// Background Cohere download (whisper still usable) must not share the recording token.
    private var downloadJobs = JobToken()
    private var pendingWav: URL?
    private var lockedTarget: LockedTarget?
    private var lockedSelectedText = ""
    private var wantsAutoPaste = false
    private var hashChecked = false
    var onHotKeyChange: (() -> Void)?
    var onMicButtonChange: (() -> Void)?
    var onHidePanel: (() -> Void)?

    func hidePanel() {
        onHidePanel?()
    }
    var onMicCaptureChange: ((Bool) -> Void)?
    private var micCaptureToken = 0
    private var oauthWatch: Task<Void, Never>?
    private let deviceKey = "malgyeol.selectedDeviceId"

    init() {
        do { personalization = try personalizationStore.load() }
        catch {
            personalizationReadable = false
            settingsNotice = "개인화 파일을 읽지 못했습니다. 기존 파일은 보존했습니다."
        }
        toggleKey = HotKeySpec.load(prefix: "toggle", fallback: .defaultToggle)
        cancelKey = HotKeySpec.load(prefix: "cancel", fallback: .defaultCancel)
        selectedDeviceId = UserDefaults.standard.string(forKey: deviceKey) ?? ""
        micButton = MicButtonSpec.load()
        if UserDefaults.standard.object(forKey: "malgyeol.polish") != nil {
            polishEnabled = UserDefaults.standard.bool(forKey: "malgyeol.polish")
        }
        muteBackgroundAudio = UserDefaults.standard.bool(forKey: "malgyeol.muteBackgroundAudio")
        if UserDefaults.standard.object(forKey: "malgyeol.polishContext") != nil {
            polishUsesContext = UserDefaults.standard.bool(forKey: "malgyeol.polishContext")
        }
        if UserDefaults.standard.object(forKey: "malgyeol.preTranscribe") != nil {
            preTranscribeEnabled = UserDefaults.standard.bool(forKey: "malgyeol.preTranscribe")
        }
        polishPlan = PolishPlan.load()
        polishPlan.save()
        polishKeyDraft = ""
        refreshOAuthStatus()
        NotificationCenter.default.addObserver(forName: .malgyeolDownload, object: nil, queue: .main) { [weak self] note in
            let frac = note.userInfo?["frac"] as? Double ?? 0
            let written = note.userInfo?["written"] as? Int64 ?? 0
            let expected = note.userInfo?["expected"] as? Int64 ?? Int64(MalgyeolInfo.cohereBytes)
            Task { @MainActor in
                guard let self else { return }
                self.downloadProgress = frac
                let mb = Double(written) / 1_000_000
                let tot = Double(expected) / 1_000_000
                self.downloadNote = String(format: "받는 중 %.0f / %.0f MB", mb, tot)
            }
        }
    }

    func refreshPermissions() {
        micStatus = recorder.permissionLabel()
        axTrusted = Paster.isTrusted()
        refreshDevices()
        let cohereOK = models.cohereSizeLooksReady()
        let whisperOK = models.whisperSizeLooksReady()
        let sizeOK = cohereOK || whisperOK
        modelReady = sizeOK
        if cohereOK {
            downloadNote = "준비됐어요. 말해도 됩니다."
            if !hashChecked {
                hashChecked = true
                models.verifyHashOffMain { [weak self] ok in
                    Task { @MainActor in
                        guard let self else { return }
                        if !ok {
                            self.modelReady = self.models.whisperSizeLooksReady()
                            self.downloadNote = self.modelReady
                                ? "기존 모델로 받아 적을 수 있습니다. 새 모델 약 451 MiB를 받는 동안에도 말할 수 있습니다."
                                : "준비 파일이 손상되어 다시 받아야 합니다"
                            self.hashChecked = false
                        }
                    }
                }
            }
        } else if whisperOK {
            downloadNote = "기존 모델로 받아 적을 수 있습니다. 새 모델 약 451 MiB를 받는 동안에도 말할 수 있습니다."
            if !hashChecked {
                hashChecked = true
                models.verifyHashOffMain { [weak self] ok in
                    Task { @MainActor in
                        guard let self else { return }
                        if !ok {
                            self.modelReady = false
                            self.downloadNote = "준비 파일이 손상되어 다시 받아야 합니다"
                            self.hashChecked = false
                        }
                    }
                }
            }
        } else {
            hashChecked = false
            if phase != .downloading {
                downloadNote = "아직 준비 안 됐어요. 받기 버튼을 누르세요."
            }
        }
        refreshHotkeyNote()
    }

    func refreshHotkeyNote(base: String? = nil) {
        var line = base ?? "\(toggleKey.label()) 시작/정지 · \(cancelKey.label()) 취소"
        if let bound = micButton, !line.contains(bound.label) {
            line += " · \(bound.label)"
        }
        hotkeyNote = line
    }

    /// 고른 마이크가 지금 있으면 그대로 쓴다. 고른 적이 없거나 사라졌으면 맥 기본 마이크를 따른다.
    /// 목록 첫 장치(BlackHole 같은 가상 장치일 수 있다)를 대신 고르지 않는다.
    nonisolated static func resolveDevice(saved: String, available: [String]) -> String {
        available.contains(saved) ? saved : ""
    }

    func setSelectedDevice(_ id: String) {
        selectedDeviceId = id
        UserDefaults.standard.set(id, forKey: deviceKey)
        micNote = MicPolicy.pick(selected: id, devices: devices, lidClosed: Recorder.isLidClosed()).reason.note ?? ""
    }

    /// 장치 목록·맥 기본 입력 표시·안내 한 줄을 새로 읽는다.
    /// 맥 기본 입력이나 장치 목록이 바뀌면 Recorder 가 메인 큐에서 다시 부른다.
    func refreshDevices() {
        recorder.onInputDevicesChange = { [weak self] in self?.refreshDevices() }
        recorder.watchInputDevices()
        devices = recorder.listDevices()
        systemInputName = devices.first(where: { $0.isSystemDefault })?.title ?? recorder.defaultInputName() ?? ""
        let saved = UserDefaults.standard.string(forKey: deviceKey) ?? ""
        selectedDeviceId = Self.resolveDevice(saved: saved, available: devices.map(\.id))
        micNote = MicPolicy.pick(selected: selectedDeviceId, devices: devices, lidClosed: Recorder.isLidClosed()).reason.note ?? ""
    }

    func beginMicButtonCapture() {
        capturingHotkey = nil
        capturingMicButton = true
        settingsNotice = "무선 마이크 버튼을 한 번 누르세요"
        micCaptureToken += 1
        let token = micCaptureToken
        onMicCaptureChange?(true)
        DispatchQueue.main.asyncAfter(deadline: .now() + 15) { [weak self] in
            guard let self, self.capturingMicButton, self.micCaptureToken == token else { return }
            self.cancelMicButtonCapture(timedOut: true)
        }
    }

    func cancelMicButtonCapture(timedOut: Bool = false) {
        capturingMicButton = false
        onMicCaptureChange?(false)
        settingsNotice = timedOut
            ? "시간이 지나 연결을 멈췄습니다. 다시 눌러 연결하세요."
            : "버튼 연결을 취소했습니다"
    }

    func applyMicButton(_ spec: MicButtonSpec) {
        spec.save()
        micButton = spec
        capturingMicButton = false
        onMicCaptureChange?(false)
        onMicButtonChange?()
        refreshHotkeyNote()
        settingsNotice = "\(spec.label) 으로 시작/정지를 연결했습니다"
    }

    func clearMicButton() {
        MicButtonSpec.clearSaved()
        micButton = nil
        capturingMicButton = false
        onMicCaptureChange?(false)
        onMicButtonChange?()
        refreshHotkeyNote()
        settingsNotice = "마이크 버튼 연결을 지웠습니다"
    }

    /// 시작/정지 키를 이 시간 넘게 누르고 있다가 떼면 떼는 순간 녹음을 끝낸다(누르고 있는 동안만 녹음).
    /// 짧게 치면 예전처럼 토글이다.
    static let holdToTalkThreshold: TimeInterval = 0.5
    private var hotkeyPressedAt: Date?

    nonisolated static func holdStopsRecording(pressDuration: TimeInterval, recording: Bool) -> Bool {
        recording && pressDuration >= holdToTalkThreshold
    }

    func toggle(fromHotkey: Bool) {
        switch phase {
        case .recording:
            hotkeyPressedAt = nil
            stopAndTranscribe()
        case .downloading, .transcribing, .polishing, .requestingMic:
            // The explicit cancel key/button remains available during processing.
            return
        default:
            hotkeyPressedAt = fromHotkey ? Date() : nil
            start(fromHotkey: fromHotkey)
        }
    }

    /// 시작/정지 키를 뗐을 때. 녹음을 시작한 그 눌림이 길었으면 여기서 멈춘다.
    func hotkeyReleased() {
        guard let pressedAt = hotkeyPressedAt else { return }
        hotkeyPressedAt = nil
        let held = Date().timeIntervalSince(pressedAt)
        guard Self.holdStopsRecording(pressDuration: held, recording: phase == .recording) else { return }
        malgyeolLog("hotkey held \(String(format: "%.2f", held))s → stop on release")
        stopAndTranscribe()
    }

    func start(fromHotkey: Bool) {
        lastError = ""
        let job = jobs.bump()
        cleanupWav()
        if fromHotkey {
            lockedTarget = TargetLock.capture()
            lockedSelectedText = TargetLock.selectedText(of: lockedTarget)
            lockedContextBefore = polishUsesContext ? TargetLock.contextBefore(lockedTarget) : ""
            wantsAutoPaste = true
            lockedSummary = lockedTarget?.summary ?? ""
            if !lockedContextBefore.isEmpty { lockedSummary += " ctx=\(lockedContextBefore.count)" }
            if let why = lockedTarget?.refusalReason {
                lastPasteNote = "시작한 곳이 \(why)이라 끝나면 자동으로 넣지 않고 결과만 보관합니다."
            } else {
                lastPasteNote = ""
            }
            malgyeolLog("lock \(lockedSummary) refuse=\(lockedTarget?.refusalReason ?? "-") job=\(job)")
        } else {
            lockedTarget = nil
            lockedSelectedText = ""
            lockedContextBefore = ""
            wantsAutoPaste = false
            lockedSummary = "창에서 시작 — 자동 붙여넣기 없음"
        }
        recordingPersonalization = personalization
        recordingBundleID = lockedTarget?.bundleId ?? ""
        editingSelection = false
        refreshPermissions()
        if !recorder.hasPermission() {
            phase = .requestingMic
            statusLine = "마이크 허용이 필요합니다"
            recorder.requestPermission { [weak self] ok in
                Task { @MainActor in
                    guard let self, self.jobs.isCurrent(job) else { return }
                    self.refreshPermissions()
                    if ok {
                        self.actuallyRecord(job: job)
                    } else {
                        self.phase = .error
                        self.lastError = "마이크가 거부되었습니다. 시스템 설정에서 입타를 허용하세요."
                        self.statusLine = "마이크 거부"
                    }
                }
            }
            return
        }
        actuallyRecord(job: job)
    }

    private func actuallyRecord(job: UInt64) {
        guard jobs.isCurrent(job) else { return }
        var nextPrepare: Double = 60
        resetSegments()
        do {
            try recorder.start(deviceId: selectedDeviceId) { [weak self] level, elapsed in
                Task { @MainActor in
                    guard let self, self.jobs.isCurrent(job), self.phase == .recording else { return }
                    self.level = level
                    self.elapsed = elapsed
                    self.trackSegments(level: level, elapsed: elapsed, job: job)
                    self.statusLine = String(format: "듣는 중 %.0f초 / %.0f초", elapsed, MalgyeolInfo.maxSeconds)
                    if elapsed >= nextPrepare {
                        nextPrepare = elapsed + 60
                        self.transcriber.prepare()
                    }
                    if elapsed >= MalgyeolInfo.maxSeconds {
                        self.stopAndTranscribe()
                    }
                }
            }
            if muteBackgroundAudio { outputMute.mute() }
            transcriber.prepare()
            recording = true
            phase = .recording
            statusLine = "듣는 중 — 같은 키로 멈춥니다"
            malgyeolLog("record start device=\(selectedDeviceId.isEmpty ? "system-default" : selectedDeviceId) job=\(job)")
        } catch {
            phase = .error
            lastError = "녹음을 시작하지 못했습니다: \(error.localizedDescription)"
            statusLine = "녹음 실패"
            malgyeolLog("record error \(error)")
        }
    }

    func cancel() {
        let job = jobs.bump()
        recorder.cancel()
        outputMute.restore()
        transcriber.cancel()
        polisher.cancel()
        if phase == .downloading {
            models.cancel()
        }
        cleanupWav()
        recording = false
        phase = .idle
        statusLine = "취소됨"
        level = 0
        elapsed = 0
        downloadProgress = 0
        wantsAutoPaste = false
        malgyeolLog("cancelled job=\(job)")
    }

    func stopAndTranscribe() {
        guard recording || phase == .recording else { return }
        malgyeolLog("record seconds=\(String(format: "%.2f", elapsed)) stop=\(elapsed >= maxSeconds ? "limit" : "user")")
        recording = false
        let job = jobs.value
        let url: URL
        outputMute.restore()
        // 미리 받아적는 중이면 마지막 구간을 따로 닫는다(stop 전에). 본 파일은 폴백용으로 그대로 받는다.
        let lastSegment = (preTranscribeEnabled && segmentCount > 0 && !segmentFailed) ? recorder.finishSegment() : nil
        do {
            url = try recorder.stop()
        } catch {
            phase = .error
            lastError = "녹음 종료 실패: \(error.localizedDescription)"
            return
        }
        pendingWav = url
        level = 0
        func acceptTranscript(_ text: String) {
            try? FileManager.default.removeItem(at: url)
            if pendingWav == url { pendingWav = nil }
            if text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                finishWithoutSpeech()
                return
            }
            rawTranscript = text
            malgyeolLog("transcript chars=\(text.count) job=\(job)")
            finishAfterTranscript(text, job: job)
        }
        func transcribeFull() {
            phase = .transcribing
            statusLine = "받아적는 중"
            transcriber.transcribe(wav: url) { [weak self] result in
                Task { @MainActor in
                    guard let self else { return }
                    guard self.jobs.isCurrent(job) else {
                        try? FileManager.default.removeItem(at: url)
                        if self.pendingWav == url { self.pendingWav = nil }
                        return
                    }
                    switch result {
                    case .success(let text):
                        acceptTranscript(text)
                    case .failure(let err):
                        try? FileManager.default.removeItem(at: url)
                        if self.pendingWav == url { self.pendingWav = nil }
                        self.phase = .error
                        self.lastError = err.message
                        self.statusLine = "받아적기 실패"
                        malgyeolLog("stt fail \(err)")
                    }
                }
            }
        }
        func runSTT() {
            guard jobs.isCurrent(job) else {
                try? FileManager.default.removeItem(at: url)
                if let lastSegment { try? FileManager.default.removeItem(at: lastSegment) }
                return
            }
            if let lastSegment, !segmentFailed, segmentCount > 0 {
                // 앞 구간들은 이미 받아적는 중이다. 마지막 구간만 더 돌리고 순서대로 잇는다.
                phase = .transcribing
                statusLine = "받아적는 중 (미리 받아적은 \(segmentCount)구간 + 마지막)"
                awaitingSegments = { [weak self] joined in
                    guard let self, self.jobs.isCurrent(job) else { return }
                    if let joined {
                        malgyeolLog("segments joined count=\(self.segmentCount) chars=\(joined.count) job=\(job)")
                        acceptTranscript(joined)
                    } else {
                        malgyeolLog("segments incomplete → full transcription job=\(job)")
                        transcribeFull()
                    }
                }
                startSegmentTranscription(url: lastSegment, job: job)
                return
            }
            if let lastSegment { try? FileManager.default.removeItem(at: lastSegment) }
            transcribeFull()
        }
        if !models.sizeLooksReady() {
            phase = .downloading
            statusLine = "받아적기 파일을 받는 중입니다"
            models.download { [weak self] err in
                Task { @MainActor in
                    guard let self else { return }
                    guard self.jobs.isCurrent(job) else {
                        try? FileManager.default.removeItem(at: url)
                        return
                    }
                    self.refreshPermissions()
                    if let err {
                        if err == "cancelled" { return }
                        try? FileManager.default.removeItem(at: url)
                        if self.pendingWav == url { self.pendingWav = nil }
                        self.phase = .error
                        self.lastError = err
                        self.statusLine = "준비 파일을 받지 못해 받아적지 못했습니다"
                    } else {
                        runSTT()
                    }
                }
            }
            return
        }
        runSTT()
    }

    func setPolishEnabled(_ on: Bool) {
        polishEnabled = on
        UserDefaults.standard.set(on, forKey: "malgyeol.polish")
    }

    func setPreTranscribeEnabled(_ on: Bool) {
        preTranscribeEnabled = on
        UserDefaults.standard.set(on, forKey: "malgyeol.preTranscribe")
    }

    /// 레벨 틱마다 부른다. 30초가 넘고 말 사이가 조용하면(또는 60초가 되면) 구간을 잘라 미리 받아적는다.
    private func trackSegments(level: Double, elapsed: Double, job: UInt64) {
        guard preTranscribeEnabled, !segmentFailed else { return }
        quietSince = SegmentPlanner.nextQuietSince(current: quietSince, level: level, elapsed: elapsed)
        guard SegmentPlanner.shouldCut(elapsed: elapsed, lastCut: lastCutElapsed, quietSince: quietSince) else { return }
        guard let url = recorder.cutSegment() else { return }
        lastCutElapsed = elapsed
        quietSince = nil
        startSegmentTranscription(url: url, job: job)
    }

    private func startSegmentTranscription(url: URL, job: UInt64) {
        let index = segmentCount
        segmentCount += 1
        segmentInFlight += 1
        malgyeolLog("segment \(index) start job=\(job)")
        transcriber.transcribe(wav: url) { [weak self] result in
            Task { @MainActor in
                try? FileManager.default.removeItem(at: url)
                guard let self, self.jobs.isCurrent(job) else { return }
                self.segmentInFlight -= 1
                switch result {
                case .success(let text):
                    self.segmentTexts[index] = text
                    malgyeolLog("segment \(index) done chars=\(text.count)")
                case .failure(let err):
                    self.segmentFailed = true
                    malgyeolLog("segment \(index) fail \(err.message)")
                }
                if self.segmentInFlight == 0, let waiting = self.awaitingSegments {
                    self.awaitingSegments = nil
                    waiting(self.segmentFailed ? nil : SegmentPlanner.join(self.segmentTexts, count: self.segmentCount))
                }
            }
        }
    }

    private func resetSegments() {
        segmentTexts = [:]
        segmentCount = 0
        segmentInFlight = 0
        segmentFailed = false
        lastCutElapsed = 0
        quietSince = nil
        awaitingSegments = nil
    }

    func setPolishUsesContext(_ on: Bool) {
        polishUsesContext = on
        UserDefaults.standard.set(on, forKey: "malgyeol.polishContext")
    }

    func setMuteBackgroundAudio(_ on: Bool) {
        muteBackgroundAudio = on
        UserDefaults.standard.set(on, forKey: "malgyeol.muteBackgroundAudio")
        if !on { outputMute.restore() }
    }

    func setPolishTier(_ tier: PolishTier) {
        var next = polishPlan
        next.tier = tier
        if tier == .free, next.provider.sendsOffDevice {
            next.provider = .apple
            next.model = PolishProvider.apple.defaultModel
        }
        polishPlan = next
        polishPlan.save()
        settingsNotice = "\(next.provider.hint)"
        refreshOAuthStatus()
    }

    func setPolishProvider(_ provider: PolishProvider) {
        if provider == .local, !LocalStudio.isInstalled {
            settingsNotice = "이 맥에는 20비·27비 파일이 없습니다. 애플 지능을 씁니다."
            var fallback = polishPlan
            fallback.provider = .apple
            fallback.model = PolishProvider.apple.defaultModel
            polishPlan = fallback
            polishPlan.save()
            return
        }
        var next = polishPlan
        next.provider = provider
        next.model = provider.defaultModel
        if provider.supportsOAuth {
            next.tier = .connected
            next.authMode = .oauth
        } else {
            next.authMode = .key
        }
        polishPlan = next
        polishPlan.save()
        polishKeyDraft = ""
        settingsNotice = provider.hint
        if !polishEnabled {
            setPolishEnabled(true)
        }
        refreshOAuthStatus()
        if polishPlan.usesOAuth {
            if oauthReady {
                settingsNotice = "\(provider.title) 연결됨"
            } else if oauthBlocked {
                settingsNotice = oauthNote
            } else {
                beginOAuthLogin()
            }
        }
    }

    func beginOAuthLogin() {
        guard polishPlan.provider.supportsOAuth else {
            settingsNotice = "이 모델은 로그인 창이 없습니다"
            return
        }
        if polishPlan.authMode != .oauth {
            polishPlan.authMode = .oauth
            polishPlan.save()
        }
        refreshOAuthStatus()
        if oauthReady {
            settingsNotice = "\(polishPlan.provider.title) 연결됨"
            return
        }
        if oauthBlocked {
            settingsNotice = oauthNote
            return
        }
        settingsNotice = OAuthCLI.startLogin(polishPlan.provider)
        watchOAuthUntilReady()
    }

    func setPolishAuthMode(_ mode: PolishAuthMode) {
        polishPlan.authMode = polishPlan.provider.supportsOAuth ? mode : .key
        polishPlan.save()
        settingsNotice = "\(polishPlan.authMode.title) 으로 연결합니다"
        refreshOAuthStatus()
    }

    func refreshOAuthStatus() {
        guard polishPlan.provider.supportsOAuth, polishPlan.tier == .connected else {
            oauthNote = ""
            oauthReady = false
            return
        }
        let probe = OAuthCLI.probe(polishPlan.provider)
        oauthNote = probe.note
        oauthReady = probe.ready
        oauthBlocked = probe.blocked
    }

    private func watchOAuthUntilReady() {
        oauthWatch?.cancel()
        oauthWatching = true
        let provider = polishPlan.provider
        oauthWatch = Task { [weak self] in
            for _ in 0..<40 {
                try? await Task.sleep(nanoseconds: 3_000_000_000)
                guard !Task.isCancelled else { return }
                let probe = OAuthCLI.probe(provider)
                await MainActor.run {
                    guard let self else { return }
                    guard self.polishPlan.provider == provider else { return }
                    self.oauthNote = probe.note
                    self.oauthReady = probe.ready
                    self.oauthBlocked = probe.blocked
                    if probe.ready {
                        self.settingsNotice = "\(provider.title) 연결됨"
                        self.oauthWatching = false
                    } else if probe.blocked {
                        self.settingsNotice = probe.note
                        self.oauthWatching = false
                    }
                }
                if probe.ready || probe.blocked { return }
            }
            await MainActor.run {
                guard let self, !Task.isCancelled else { return }
                self.oauthWatching = false
                if !self.oauthReady {
                    self.settingsNotice = "아직 로그인이 안 됐습니다. 브라우저에서 끝난 뒤 다시 눌러 보세요"
                }
            }
        }
    }

    func setLocalPolishModel(_ model: LocalPolishModel) {
        guard model.isPresent else {
            settingsNotice = "이 맥에는 \(model.title) 파일이 없습니다"
            return
        }
        var next = polishPlan
        next.provider = .local
        next.model = model.rawValue
        polishPlan = next
        polishPlan.save()
        settingsNotice = "\(model.title) 로 골랐습니다"
    }

    func savePolishKey() {
        KeychainBox.set(polishKeyDraft, provider: polishPlan.provider)
        polishKeyDraft = ""
        settingsNotice = KeychainBox.hasKey(polishPlan.provider) ? "키를 저장했습니다" : "키를 지웠습니다"
    }

    func clearPolishKey() {
        KeychainBox.delete(provider: polishPlan.provider)
        polishKeyDraft = ""
        settingsNotice = "키를 지웠습니다"
    }

    private func finishAfterTranscript(_ text: String, job: UInt64) {
        editingSelection = SpeechCleaner.command(from: text) == .editSelection
        guard polishEnabled else {
            if editingSelection {
                transcript = text
                phase = .idle
                statusLine = "글 편집은 설정에서 다듬기를 켜고 연결한 뒤 사용할 수 있습니다"
                wantsAutoPaste = false
                return
            }
            transcript = recordingPersonalization.applyingVocabulary(to: text)
            phase = .idle
            statusLine = "받아 적었습니다"
            finishWithPasteIfNeeded()
            return
        }
        phase = .polishing
        statusLine = "말한 글을 다듬는 중"
        let selected = lockedSelectedText
        polisher.polish(raw: text, selected: selected, plan: polishPlan, personalization: recordingPersonalization, bundleID: recordingBundleID, contextBefore: lockedContextBefore) { [weak self] result in
            Task { @MainActor in
                guard let self, self.jobs.isCurrent(job) else { return }
                self.transcript = result.skipPaste ? text : result.text
                self.phase = .idle
                self.statusLine = result.note
                if result.skipPaste {
                    self.wantsAutoPaste = false
                    self.lastPasteNote = result.note
                    return
                }
                malgyeolLog("polish usedModel=\(result.usedModel) provider=\(self.polishPlan.provider.rawValue) chars=\(result.text.count)")
                self.finishWithPasteIfNeeded()
            }
        }
    }

    private func finishWithPasteIfNeeded() {
        if personalization.historyEnabled {
            updatePersonalization { $0.remember(raw: rawTranscript, text: transcript, appName: lockedTarget?.appName ?? "입타") }
        }
        guard wantsAutoPaste, let locked = lockedTarget else {
            lastPasteNote = "창에서 시작했거나 대상이 없어 자동으로 넣지 않았습니다. 복사를 쓰세요."
            return
        }
        wantsAutoPaste = false
        if !Paster.isTrusted() {
            lastPasteNote = "손쉬운 사용이 꺼져 있습니다. 결과는 보관했습니다."
            statusLine = lastPasteNote
            return
        }
        if editingSelection && TargetLock.selectedText() != lockedSelectedText {
            lastPasteNote = "선택한 글이 바뀌어 자동으로 넣지 않았습니다. 결과를 확인하고 복사하세요."
            statusLine = lastPasteNote
            return
        }
        lastPasteTarget = locked
        let note = paster.pasteLocked(transcript, expected: locked)
        lastPasteNote = note
        statusLine = note
        malgyeolLog("paste \(note)")
        if Paster.noteMeansPasted(note) {
            scheduleCorrectionCheck(target: locked, inserted: transcript, contextTail: String(lockedContextBefore.suffix(40)))
        }
    }

    /// 자동으로 넣고 10초 뒤 그 칸을 한 번 읽어, 사용자가 고친 단어를 후보로 저장한다(설정에서 켠 경우만).
    private func scheduleCorrectionCheck(target: LockedTarget, inserted: String, contextTail: String) {
        guard personalization.correctionLearningEnabled, !inserted.isEmpty, let el = target.element else { return }
        DispatchQueue.main.asyncAfter(deadline: .now() + CorrectionLearning.checkDelay) { [weak self] in
            guard let self, self.personalization.correctionLearningEnabled else { return }
            guard (TargetLock.axInt(el, kAXNumberOfCharactersAttribute as String) ?? 0) <= 50_000 else { return }
            let value = TargetLock.axString(el, kAXValueAttribute as String)
            guard !value.isEmpty, !value.contains(inserted) else { return }
            guard let region = CorrectionLearning.editedRegion(in: value, contextTail: contextTail, insertedCount: inserted.count) else { return }
            let pairs = CorrectionLearning.pairs(inserted: inserted, edited: region.text, editedTruncated: region.truncated)
            guard !pairs.isEmpty else { return }
            let notice = self.settingsNotice
            self.updatePersonalization { $0.rememberCorrections(pairs, appName: target.appName) }
            self.settingsNotice = notice
            malgyeolLog("correction candidates +\(pairs.count) app=\(target.appName)")
        }
    }

    func setCorrectionLearningEnabled(_ enabled: Bool) {
        updatePersonalization {
            $0.correctionLearningEnabled = enabled
            if !enabled { $0.corrections.removeAll() }
        }
    }

    func deleteCorrections(_ id: UUID? = nil) {
        updatePersonalization {
            if let id { $0.corrections.removeAll { $0.id == id } }
            else { $0.corrections.removeAll() }
        }
    }

    /// 후보를 개인 사전에 올린다. 등록되면 후보에서 뺀다.
    func promoteCorrection(_ id: UUID) {
        guard let candidate = personalization.corrections.first(where: { $0.id == id }) else { return }
        updatePersonalization {
            try $0.addVocabulary(heard: candidate.heard, spelling: candidate.spelling)
            $0.corrections.removeAll { $0.id == id }
        }
    }

    /// 마지막으로 넣으려던 칸에 지금 결과를 다시 넣는다(자동 넣기가 거부됐거나 글을 지웠을 때).
    func pasteTranscriptAgain() {
        guard !transcript.isEmpty else { return }
        guard let target = lastPasteTarget else {
            statusLine = "다시 넣을 대상이 없습니다. 단축키로 시작한 녹음만 대상이 남습니다. 복사를 쓰세요."
            lastPasteNote = statusLine
            return
        }
        guard Paster.isTrusted() else {
            statusLine = "손쉬운 사용이 꺼져 있어 넣지 못했습니다. 복사를 쓰세요."
            lastPasteNote = statusLine
            return
        }
        let note = paster.pasteLocked(transcript, expected: target)
        statusLine = note
        lastPasteNote = note
        malgyeolLog("paste again \(note)")
    }

    func finishWithoutSpeech() {
        phase = .idle
        wantsAutoPaste = false
        lastPasteNote = ""
        statusLine = transcript.isEmpty ? "알아들은 내용이 없습니다. 다시 녹음해 주세요." : "알아들은 내용이 없어 이전 결과를 유지했습니다. 다시 녹음해 주세요."
    }

    func restoreRawTranscript() {
        guard phase == .idle || phase == .error, !rawTranscript.isEmpty else { return }
        transcript = rawTranscript
        wantsAutoPaste = false
        lockedTarget = nil
        lockedSelectedText = ""
        lastPasteNote = ""
        statusLine = "받아적은 원문을 복구했습니다. 확인 후 복사하세요."
    }

    func copyTranscript() {
        guard !transcript.isEmpty else { return }
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(transcript, forType: .string)
        statusLine = "복사했습니다"
        lastPasteNote = statusLine
    }

    private func updatePersonalization(_ change: (inout Personalization) throws -> Void) {
        guard personalizationReadable else {
            settingsNotice = "기존 개인화 파일을 읽을 수 없어 덮어쓰지 않았습니다."
            return
        }
        do {
            var updated = personalization
            try change(&updated)
            try personalizationStore.save(updated)
            personalization = updated
            settingsNotice = "저장했습니다"
        } catch {
            settingsNotice = error.localizedDescription
            lastError = "개인화 저장 실패: " + error.localizedDescription
        }
    }

    func addVocabulary(heard: String, spelling: String) {
        updatePersonalization { try $0.addVocabulary(heard: heard, spelling: spelling) }
    }

    func removeVocabulary(_ id: UUID) {
        updatePersonalization { $0.vocabulary.removeAll { $0.id == id } }
    }

    func refreshWritingApps() {
        var choices = personalization.tones
        for app in NSWorkspace.shared.runningApplications where app.activationPolicy == .regular {
            guard let id = app.bundleIdentifier, id != MalgyeolInfo.bundleId,
                  !choices.contains(where: { $0.bundleID == id }) else { continue }
            choices.append(AppToneRule(bundleID: id, name: app.localizedName ?? id, tone: .original))
        }
        writingApps = choices.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
    }

    func setWritingTone(bundleID: String, tone: WritingTone) {
        guard let app = writingApps.first(where: { $0.bundleID == bundleID }) else { return }
        updatePersonalization {
            $0.tones.removeAll { $0.bundleID == bundleID }
            if tone != .original, $0.tones.count < 200 {
                $0.tones.append(AppToneRule(bundleID: bundleID, name: app.name, tone: tone))
            }
        }
    }

    func removeWritingTone(_ bundleID: String) {
        updatePersonalization { $0.tones.removeAll { $0.bundleID == bundleID } }
    }

    func setHistoryEnabled(_ enabled: Bool) {
        updatePersonalization {
            $0.historyEnabled = enabled
            if !enabled { $0.history.removeAll() }
        }
    }

    func deleteHistory(_ id: UUID? = nil) {
        updatePersonalization {
            if let id { $0.history.removeAll { $0.id == id } }
            else { $0.history.removeAll() }
        }
    }

    func restoreHistory(_ record: DictationRecord) {
        guard phase == .idle || phase == .error else { return }
        lastError = ""
        transcript = record.text
        rawTranscript = record.raw
        wantsAutoPaste = false
        lockedTarget = nil
        lockedSelectedText = ""
        lockedSummary = "기록에서 복구 — 원하는 곳에 복사해서 넣으세요"
        lastPasteNote = ""
        statusLine = "복구했습니다. 복사해서 원하는 칸에 붙여넣으세요."
    }

    func ensureCohereModels() {
        if models.cohereSizeLooksReady() { return }
        downloadModel()
    }

    func downloadModel() {
        let keepWhisper = models.whisperSizeLooksReady() && !models.cohereSizeLooksReady()
        let job: UInt64
        if keepWhisper {
            job = downloadJobs.bump()
            downloadNote = "새 모델을 받는 중 · 약 451 MiB · 그동안 기존 모델로 받아 적습니다"
        } else {
            job = jobs.bump()
            phase = .downloading
            statusLine = "받아적기 파일을 받습니다"
        }
        downloadProgress = 0
        models.download { [weak self] err in
            Task { @MainActor in
                guard let self else { return }
                if keepWhisper {
                    guard self.downloadJobs.isCurrent(job) else { return }
                } else {
                    guard self.jobs.isCurrent(job) else { return }
                }
                self.hashChecked = false
                self.refreshPermissions()
                let busy = self.phase == .recording || self.phase == .transcribing
                    || self.phase == .polishing || self.phase == .requestingMic
                if let err {
                    if err == "cancelled" {
                        if keepWhisper {
                            self.restoreKeepWhisperDownloadNote()
                            return
                        }
                        self.phase = .idle
                        self.statusLine = "받기를 취소했습니다"
                        return
                    }
                    if keepWhisper {
                        self.restoreKeepWhisperDownloadNote()
                        if !busy {
                            self.phase = .idle
                            self.statusLine = "새 모델을 받지 못했습니다. 기존 모델로 받아 적을 수 있습니다."
                        }
                        self.lastError = err
                        return
                    }
                    self.phase = .error
                    self.lastError = err
                    self.statusLine = "받기 실패 — 다시 시도할 수 있습니다"
                } else {
                    if keepWhisper {
                        if !busy {
                            self.phase = .idle
                            self.statusLine = "말한 소리를 글로 바꿀 준비가 되었습니다"
                        }
                    } else {
                        self.phase = .idle
                        self.statusLine = "말한 소리를 글로 바꿀 준비가 되었습니다"
                    }
                    self.transcriber.prepare()
                }
            }
        }
    }

    /// Keep-whisper download must not leave 「받는 중」 after cancel or failure.
    private func restoreKeepWhisperDownloadNote() {
        if models.cohereSizeLooksReady() {
            downloadNote = "준비됐어요. 말해도 됩니다."
        } else if models.whisperSizeLooksReady() {
            downloadNote = "기존 모델로 받아 적을 수 있습니다. 새 모델 약 451 MiB를 받는 동안에도 말할 수 있습니다."
        } else if downloadNote.contains("받는 중") {
            downloadNote = "아직 준비 안 됐어요. 받기 버튼을 누르세요."
        }
    }

    func openProviderInstallPage() {
        guard let url = polishPlan.provider.installURL else {
            settingsNotice = "받는 곳 주소를 모릅니다"
            return
        }
        NSWorkspace.shared.open(url)
        settingsNotice = "\(polishPlan.provider.title) 받는 곳을 열었습니다"
    }

    func openMicSettings() { PrivacySettings.openMicrophone() }
    func openAxSettings() {
        _ = Paster.promptTrust()
        PrivacySettings.openAccessibility()
    }

    func applyHotKeys(toggle: HotKeySpec, cancel: HotKeySpec) {
        toggle.save(prefix: "toggle")
        cancel.save(prefix: "cancel")
        toggleKey = toggle
        cancelKey = cancel
        capturingHotkey = nil
        capturingMicButton = false
        onMicCaptureChange?(false)
        onHotKeyChange?()
        refreshPermissions()
    }

    private func cleanupWav() {
        if let u = pendingWav {
            try? FileManager.default.removeItem(at: u)
            pendingWav = nil
        }
    }
}
