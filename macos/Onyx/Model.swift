import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct ToolChip: Identifiable {
    let id = UUID()
    var name: String
    var detail: String
    var risk: Int
    var phase: String  // running | ok | failed | declined | blocked
    var ms: Int = 0
}

struct Attachment: Identifiable, Equatable {
    let id = UUID()
    let path: String
    var name: String { (path as NSString).lastPathComponent }
    var status = "ready to send"  // reading | page 3/12 | ready | error
    var summary = ""
    var isImage: Bool {
        ["png", "jpg", "jpeg", "heic", "heif", "tif", "tiff", "gif", "bmp", "webp"].contains((path as NSString).pathExtension.lowercased())
    }
}

/// One request and everything that happened while answering it.
struct Turn: Identifiable {
    let id = UUID()
    var request: String
    var source: String
    var files: [String] = []
    var tools: [ToolChip] = []
    var answer = ""
    var status = "working"  // working | done | stopped | error
    var footnote = ""
}

struct ConfirmRequest: Identifiable {
    let id: String
    let what: String
    let why: String
}

/// Everything the notch UI shows. Updated from engine events on the main thread.
final class OnyxModel: ObservableObject {
    @Published var expanded = false
    @Published var state = "starting"
    @Published var detail = "Starting up"
    @Published var ready = false
    @Published var turns: [Turn] = []
    @Published var heard = ""
    @Published var confirm: ConfirmRequest?
    @Published var level: Double = 0
    @Published var handsFree = true
    @Published var speak = true
    @Published var screenOn = false
    @Published var learning = false
    @Published var duplex = false
    @Published var input = ""
    @Published var pending: [Attachment] = []  // attached, not sent yet
    @Published var errorText = ""
    @Published var stats = ""
    @Published var footnote = ""
    @Published var peek = false  // pointer is over the closed notch
    @Published var dropTargeted = false
    @Published var teachSteps = 0
    @Published var micBands = [Double](repeating: 0, count: 9)  // your voice, live
    @Published var outBands = [Double](repeating: 0, count: 9)  // ONYX's voice, live

    var notchSize = CGSize(width: 200, height: 32)
    var hasNotch = true
    var wantsFocus = false
    var hovering = false { didSet { if hovering { cancelAutoCollapse() } else if state == "idle" { scheduleAutoCollapse() } } }
    weak var backend: Backend?
    let audio = AudioIO()
    private var collapseWork: DispatchWorkItem?

    static let expandedSize = CGSize(width: 600, height: 430)
    static let ear: CGFloat = 14

    var busy: Bool { ["listening", "transcribing", "thinking", "speaking", "waiting", "reading", "teaching"].contains(state) }
    var liveActivity: Bool { !expanded && busy }
    var current: Turn? { turns.last }

    /// Size of the black shape: the notch itself, the notch with "wings" while working, or the full panel.
    var shapeSize: CGSize {
        if expanded { return Self.expandedSize }
        if liveActivity { return CGSize(width: notchSize.width + 2 * 62, height: notchSize.height) }
        if peek || dropTargeted { return CGSize(width: notchSize.width + 2 * 6 + 16, height: notchSize.height + 5) }
        return CGSize(width: notchSize.width + 2 * 6, height: notchSize.height)
    }

    var stateLabel: String {
        switch state {
        case "starting": return detail.isEmpty ? "Starting up" : detail
        case "listening": return "Listening…"
        case "transcribing": return "Got it…"
        case "thinking": return "Thinking…"
        case "reading": return detail.isEmpty ? "Reading your file…" : "Reading \(detail)…"
        case "waiting": return "Needs your OK"
        case "speaking": return duplex ? "Speaking · talk to interrupt" : "Speaking"
        case "teaching": return "Watching you · \(teachSteps) step\(teachSteps == 1 ? "" : "s")"
        case "error": return "Something went wrong"
        default: return ready ? (duplex ? "Ready · just talk" : "Ready") : detail
        }
    }

    // MARK: actions

    func toggle() { expanded ? collapse() : expand(focus: true) }

    func expand(focus: Bool) {
        cancelAutoCollapse()
        wantsFocus = focus
        if !expanded { expanded = true; backend?.send(["type": "panel", "open": true]) }
    }

    func collapse() {
        cancelAutoCollapse()
        guard confirm == nil, state != "teaching" else { return }  // never hide an approval or a recording
        if expanded { expanded = false; backend?.send(["type": "panel", "open": false]) }
    }

    func ask(_ text: String) {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        let files = pending.filter { $0.status != "error" }.map(\.path)
        guard !t.isEmpty || !files.isEmpty else { return }
        backend?.send(["type": "ask", "text": t, "attachments": files])
        input = ""
        pending.removeAll()
    }

    func submit() { ask(input) }
    /// Push to talk: start the echo-cancelled mic only now, then listen.
    func listen() {
        if audio.running { backend?.send(["type": "listen"]); return }
        state = "listening"  // immediate feedback while the audio engine starts
        startAudio { [weak self] _ in self?.backend?.send(["type": "listen"]) }
    }
    func undo() { backend?.send(["type": "undo"]) }
    func stopSpeaking() { audio.stopPlayback(); backend?.send(["type": "stop"]) }
    func teach(_ on: Bool) { backend?.send(["type": on ? "teach_start" : "teach_stop"]) }

    func clearConversation() {
        turns.removeAll()
        pending.removeAll()
        backend?.send(["type": "reset"])
    }

    func reply(_ approve: Bool) {
        guard let c = confirm else { return }
        backend?.send(["type": "confirm_reply", "id": c.id, "approve": approve])
        confirm = nil
    }

    func setToggle(_ key: String, _ value: Bool) {
        backend?.send(["type": "set", "key": key, "value": value])
    }

    // MARK: attachments

    func attach(_ urls: [URL]) {
        for url in urls where url.isFileURL {
            if !pending.contains(where: { $0.path == url.path }) { pending.append(Attachment(path: url.path)) }
        }
        if !urls.isEmpty { expand(focus: true) }
    }

    func choose() {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = true
        panel.canChooseDirectories = false
        panel.allowedContentTypes = [.pdf, .image, .plainText, .rtf, .html, .text, .data]
        panel.message = "Attach files for ONYX to read: PDFs, scans, images, documents"
        panel.level = NSWindow.Level(rawValue: NSWindow.Level.mainMenu.rawValue + 4)
        NSApp.activate(ignoringOtherApps: true)
        if panel.runModal() == .OK { attach(panel.urls) }
    }

    /// Paste an image or files from the clipboard. Returns false if there was nothing to attach.
    func pasteFromClipboard() -> Bool {
        let pb = NSPasteboard.general
        if let urls = pb.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL], !urls.isEmpty {
            attach(urls)
            return true
        }
        guard pb.string(forType: .string) == nil, let image = NSImage(pasteboard: pb),
              let tiff = image.tiffRepresentation, let rep = NSBitmapImageRep(data: tiff),
              let png = rep.representation(using: .png, properties: [:]) else { return false }
        let dir = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".onyx/attachments")
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        let url = dir.appendingPathComponent("Pasted image \(Int(Date().timeIntervalSince1970)).png")
        guard (try? png.write(to: url)) != nil else { return false }
        attach([url])
        return true
    }

    func removePending(_ a: Attachment) { pending.removeAll { $0.id == a.id } }

    // MARK: engine events

    func handle(_ e: [String: Any]) {
        let str = { (k: String) in e[k] as? String ?? "" }
        let kind = str("type")
        if !["level", "delta", "play", "mic"].contains(kind) { Log.write("event \(kind) \(str("state"))\(str("message"))") }
        switch kind {
        case "status":
            state = str("state")
            detail = str("detail")
            if state == "idle" { level = 0; scheduleAutoCollapse() } else { cancelAutoCollapse() }
            if state == "teaching" { expand(focus: false) }
        case "ready":
            ready = true
            handsFree = e["hands_free"] as? Bool ?? true
            speak = e["speak"] as? Bool ?? true
            learning = e["learning"] as? Bool ?? false
            let screen = str("screen")
            screenOn = screen == "live"
            stats = "\(str("model")) · \(e["tools"] as? Int ?? 0) tools · on-device"
            footnote = ""
            if handsFree { startAudio() }  // otherwise the mic stays off until you click it
        case "voice":
            duplex = str("status") == "duplex"
        case "wake":
            expand(focus: false)
        case "level":
            level = e["rms"] as? Double ?? 0
        case "heard":
            heard = str("text")
        case "request":
            turns.append(Turn(request: str("text"), source: str("source"), files: pendingSent))
            pendingSent = []
            if turns.count > 30 { turns.removeFirst(turns.count - 30) }
            errorText = ""
        case "attachment":
            let name = str("name")
            if !pendingSent.contains(name) { pendingSent.append(name) }
            uploads[name] = (str("status"), str("summary"))
        case "delta":
            mutateCurrent { $0.answer += str("text") }
        case "retract":
            mutateCurrent { $0.answer = "" }
        case "tool":
            let name = str("name")
            if str("phase") == "start" {
                let args = (e["args"] as? [String: Any] ?? [:]).values.compactMap { v -> String? in
                    let s = "\(v)"; return s.isEmpty ? nil : String(s.prefix(28))
                }.joined(separator: ", ")
                mutateCurrent { $0.tools.append(ToolChip(name: name, detail: args, risk: e["risk"] as? Int ?? 0, phase: "running")) }
            } else {
                mutateCurrent { turn in
                    guard let i = turn.tools.lastIndex(where: { $0.name == name && $0.phase == "running" }) else { return }
                    let decision = str("decision")
                    turn.tools[i].ms = e["ms"] as? Int ?? 0
                    turn.tools[i].phase = decision == "declined" ? "declined" : decision == "deny" ? "blocked"
                        : ((e["ok"] as? Bool ?? false) ? "ok" : "failed")
                }
            }
        case "confirm":
            confirm = ConfirmRequest(id: str("id"), what: str("what"), why: str("why"))
            expand(focus: false)
        case "confirm_done":
            if confirm?.id == str("id") { confirm = nil }
        case "answer":
            let ms = e["ms"] as? Int ?? 0
            let steps = e["steps"] as? Int ?? 1
            mutateCurrent {
                $0.answer = str("text")
                $0.status = "done"
                if ms > 0 { $0.footnote = String(format: "%.1fs · %d step%@", Double(ms) / 1000, steps, steps == 1 ? "" : "s") }
            }
        case "cancelled":
            mutateCurrent { $0.status = "stopped"; if $0.answer.isEmpty { $0.answer = "" } }
        case "barge_in":
            audio.stopPlayback()
        case "play":
            if let b64 = e["pcm"] as? String, let data = Data(base64Encoded: b64) {
                audio.play(id: e["id"] as? Int ?? 0, sampleRate: e["sr"] as? Double ?? 24000, pcm: data)
            }
        case "stop_audio":
            audio.stopPlayback()
        case "mic_restart":  // the engine asked for fresh audio (e.g. it stalled): restart and listen
            audio.stop()
            startAudio { [weak self] _ in self?.backend?.send(["type": "listen"]) }
        case "mic_off":  // the conversation you started is over: release the microphone
            audio.stop()
            micBands = Array(repeating: 0, count: micBands.count)
            outBands = Array(repeating: 0, count: outBands.count)
            backend?.send(["type": "audio_stopped"])
        case "settings":
            handsFree = e["hands_free"] as? Bool ?? handsFree
            if handsFree && !audio.running { startAudio() }
            speak = e["speak"] as? Bool ?? speak
            screenOn = e["screen"] as? Bool ?? screenOn
            learning = e["learning"] as? Bool ?? learning
        case "teach":
            teachSteps = e["steps"] as? Int ?? teachSteps
        case "error":
            errorText = str("message")
            mutateCurrent { if $0.status == "working" { $0.status = "error" } }
            if !ready { state = "error"; expand(focus: false) }
        default:
            break
        }
    }

    @Published var uploads: [String: (String, String)] = [:]  // name -> (status, summary)
    private var pendingSent: [String] = []
    private var stallRestarts = 0

    private func mutateCurrent(_ change: (inout Turn) -> Void) {
        guard !turns.isEmpty else { return }
        change(&turns[turns.count - 1])
    }

    private func startAudio(then done: ((Bool) -> Void)? = nil) {
        guard !audio.running else { done?(true); return }
        audio.onMic = { [weak self] data in
            self?.backend?.send(["type": "mic", "pcm": data.base64EncodedString()])
        }
        audio.onBands = { [weak self] mic, out in
            guard let self else { return }
            // Fast attack, slower decay: bars jump with each syllable and fall back smoothly.
            func blend(_ old: [Double], _ new: [Float]) -> [Double] {
                zip(old, new).map { o, n in Double(n) > o ? Double(n) : o * 0.82 + Double(n) * 0.18 }
            }
            if let mic { self.micBands = blend(self.micBands, mic); self.level = self.micBands.max() ?? 0 }
            if let out { self.outBands = blend(self.outBands, out) }
        }
        audio.onPlayed = { [weak self] id in
            self?.backend?.send(["type": "played", "id": id])
        }
        audio.onStall = { [weak self] in
            guard let self else { return }
            self.stallRestarts += 1
            self.audio.stop()
            if self.stallRestarts <= 2 {
                Log.write("audio: restarting the stalled engine (\(self.stallRestarts)/2)")
                self.audio.start { _ in }
            } else {
                self.backend?.send(["type": "audio_failed"])
                self.footnote = "The microphone engine isn't delivering audio; using the basic mic"
            }
        }
        audio.start { [weak self] ok in
            guard let self else { return }
            if ok {
                self.backend?.send(["type": "audio_ready", "aec": self.audio.echoCancelling])
            } else {
                self.backend?.send(["type": "audio_failed"])
                self.footnote = "Microphone off: allow ONYX in Privacy & Security > Microphone"
            }
            done?(ok)
        }
    }

    // MARK: auto-collapse

    func scheduleAutoCollapse() {
        guard expanded else { return }
        cancelAutoCollapse()
        let work = DispatchWorkItem { [weak self] in
            guard let self, self.expanded, !self.hovering, self.confirm == nil, self.input.isEmpty, self.pending.isEmpty,
                  self.state == "idle", self.current?.status == "done" else { return }
            Log.write("auto-collapse")
            self.expanded = false
            self.backend?.send(["type": "panel", "open": false])
        }
        collapseWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 12, execute: work)
    }

    func cancelAutoCollapse() {
        collapseWork?.cancel()
        collapseWork = nil
    }
}
