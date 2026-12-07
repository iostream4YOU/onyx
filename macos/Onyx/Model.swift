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

/// What the notch is showing. Each has its own size; the shape springs between them.
enum Island: Equatable {
    case idle, peek, timer, music, musicCard, listening, dictating, working, thinking, result, confirm, alarm, expanded
}

struct LiveTimer: Identifiable, Equatable {
    let id = UUID()
    let label: String
    let ends: Date
}

struct ConfirmRequest: Identifiable {
    let id: String
    let what: String
    let why: String
    var tool = ""
    var composer = ""                   // mail | whatsapp: show an editable composer, not Allow/Deny
    var args: [String: String] = [:]
}

/// One line on the Hub's History page: a request ONYX handled, or something you dictated.
struct HubRow: Identifiable, Equatable {
    let id = UUID()
    var ts: Date
    var kind: String        // agent | dictation
    var request: String
    var answer: String
    var ms: Int
    var fast: Bool
    var ok: Bool
    var tools: [String]
    var app: String
}

struct Replacement: Identifiable, Equatable {
    let id = UUID()
    var from: String
    var to: String
}

/// How dictation writes: polish level, a style per kind of app, your spellings and shortcuts.
struct DictationProfile: Equatable {
    var polish = "light"
    var styles: [String: String] = ["personal": "casual", "work": "formal", "email": "formal", "other": "formal"]
    var dictionary: [String] = []
    var replacements: [Replacement] = []
}

/// A connector on the Apps page (Gmail, Apple Music, Maps, WhatsApp).
struct ConnectorInfo: Identifiable, Equatable {
    let id: String
    var name: String
    var blurb: String
    var symbol: String
    var app: String
    var enabled: Bool
    var state: String   // ready | limited
    var detail: String
}

/// Everything the notch UI shows. Updated from engine events on the main thread.
final class OnyxModel: ObservableObject {
    @Published var expanded = false { didSet { if oldValue != expanded { refresh() } } }
    @Published var state = "starting"
    @Published var detail = "Starting up"
    @Published var ready = false
    @Published var turns: [Turn] = []
    @Published var heard = ""
    @Published var confirm: ConfirmRequest? { didSet { refresh() } }
    /// Fast-changing values live in their own objects so they don't redraw the whole UI (see Face.swift).
    let meter = Meter()
    let gaze = Gaze()
    @Published var handsFree = true
    @Published var speak = true
    @Published var screenOn = false
    @Published var learning = false
    @Published var duplex = false
    @Published var input = "" { didSet { if input != oldValue { typed() } } }
    private var typingWork: DispatchWorkItem?

    /// Tell the engine what's being typed (debounced), so it can wake the model early if the request will need it.
    private func typed() {
        typingWork?.cancel()
        let text = input
        guard text.count >= 8 else { return }
        let w = DispatchWorkItem { [weak self] in self?.backend?.send(["type": "typing", "text": text]) }
        typingWork = w
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.5, execute: w)
    }
    @Published var pending: [Attachment] = []  // attached, not sent yet
    @Published var errorText = ""
    @Published var stats = ""
    @Published var footnote = ""
    @Published var peek = false { didSet { if oldValue != peek { refresh() } } }  // pointer is over the closed notch
    @Published var dropTargeted = false { didSet { if oldValue != dropTargeted { refresh() } } }
    @Published var teachSteps = 0

    // The compact island
    @Published private(set) var island: Island = .idle
    @Published var captionStable = ""   // live caption: the part that has settled
    @Published var captionFresh = ""    // ...and the words that just arrived (drawn lighter, then settle)
    @Published var status = ""          // what ONYX is doing right now ("Searching YouTube for ...")
    @Published var resultText = ""
    @Published var resultOK = true
    @Published var resultBadge = ""     // "⚡ 38 ms" for instant commands, "2.1 s" otherwise
    @Published var resultIcon = ""      // SF Symbol override (timer done, typed)
    @Published var successTick = 0      // bumps -> the ring traces the island once
    @Published var errorTick = 0        // bumps -> the island shakes
    @Published var timers: [LiveTimer] = []
    @Published var ringing: (label: String, at: String)?  { didSet { refresh() } }  // an alarm going off
    @Published var pttMode: String?     // "command" | "dictate" while a talk key is held
    @Published var track: Track?        // what Apple Music / Spotify is playing
    @Published var artwork: NSImage?
    @Published var artTint: Color = Color(red: 1, green: 0.35, blue: 0.55)
    @Published var connectors: [ConnectorInfo] = []
    // The Hub window
    @Published var hubStats: [String: Int] = [:]
    @Published var hubHistory: [HubRow] = []
    @Published var dictation = DictationProfile()
    @Published var userName = ""
    @Published var mapsApp = "Apple Maps"
    @Published var browserName = "Brave Browser"
    var openHub: (() -> Void)?
    @Published var activeTool = ""      // the tool running now, for its app's icon in the island
    private var musicPeekUntil = Date.distantPast  // after "play X", show the music card instead of a caption
    var nowPlaying: NowPlaying?
    private var resultUntil = Date.distantPast
    private var islandWork: DispatchWorkItem?
    private var settleWork: DispatchWorkItem?
    private var pttStartWork: DispatchWorkItem?

    var notchSize = CGSize(width: 200, height: 32)
    var hasNotch = true
    var wantsFocus = false
    var hovering = false {
        didSet {
            guard oldValue != hovering else { return }
            if hovering { cancelAutoCollapse(); hoverStart = Date() } else { hoverEnd = Date(); if state == "idle" { scheduleAutoCollapse() } }
            if island == .music || island == .musicCard {
                // Open the music card only after a short dwell, and keep it briefly after the pointer
                // leaves, so passing the top of the screen doesn't pop it and reaching for a button doesn't close it.
                DispatchQueue.main.asyncAfter(deadline: .now() + (hovering ? 0.3 : 0.36)) { [weak self] in self?.refresh() }
            }
        }
    }
    private var hoverStart = Date.distantFuture
    private var hoverEnd = Date.distantPast
    private var hoverIntent: Bool {
        hovering ? Date().timeIntervalSince(hoverStart) >= 0.28 : (island == .musicCard && Date().timeIntervalSince(hoverEnd) < 0.34)
    }
    weak var backend: Backend?
    let audio = AudioIO()
    private var collapseWork: DispatchWorkItem?

    static let expandedSize = CGSize(width: 600, height: 430)
    static let ear: CGFloat = 14
    static let faceWing: CGFloat = 26
    static let chin: CGFloat = 20  // the strip under the camera where the eyes sit at rest

    var busy: Bool { ["listening", "transcribing", "thinking", "speaking", "waiting", "reading", "teaching"].contains(state) }
    var current: Turn? { turns.last }

    /// Size of the black shape for each island state.
    var shapeSize: CGSize { size(for: island) }

    static let rowHeight: CGFloat = 40

    func size(for i: Island) -> CGSize {
        let nw = notchSize.width, nh = notchSize.height
        switch i {
        // At rest the notch grows a small chin under the camera for the eyes.
        case .idle: return CGSize(width: nw + 12, height: nh + Self.chin)
        case .peek: return CGSize(width: nw + 34, height: nh + Self.chin + 6)
        case .timer: return CGSize(width: nw + 156, height: nh)
        case .music: return CGSize(width: nw + 112, height: nh)
        case .musicCard: return CGSize(width: max(nw + 270, 480), height: nh + 90)
        case .listening, .dictating, .working, .thinking:
            return CGSize(width: max(nw + 210, 430), height: nh + Self.rowHeight)
        case .result:
            let font = NSFont.systemFont(ofSize: 13.5, weight: .medium)
            let textW = (resultText as NSString).size(withAttributes: [.font: font]).width
            let w = min(470, max(nw + 170, textW + 2 * Self.ear + 50))
            return CGSize(width: w, height: nh + 16 + CGFloat(resultLines(width: w)) * 18 + 10)
        case .confirm:
            switch confirm?.composer ?? "" {
            case "mail" where confirm?.args["message_id"] == nil: return CGSize(width: max(nw + 330, 540), height: nh + 252)
            case "mail", "whatsapp": return CGSize(width: max(nw + 300, 510), height: nh + 150)
            default: return CGSize(width: max(nw + 260, 480), height: nh + 104)
            }
        case .alarm: return CGSize(width: max(nw + 240, 460), height: nh + 96)
        case .expanded: return Self.expandedSize
        }
    }

    /// The iris's position on screen (it looks at the cursor from here).
    func irisCenter(in screen: NSRect) -> NSPoint {
        let w = shapeSize.width, nh = notchSize.height
        let left = screen.midX - w / 2
        switch island {
        case .idle, .peek: return NSPoint(x: screen.midX, y: screen.maxY - nh - Self.chin / 2)
        case .expanded: return NSPoint(x: left + Self.ear + 18 + 13, y: screen.maxY - nh - 20)
        default: return NSPoint(x: left + Self.ear + 12 + 9, y: screen.maxY - nh / 2)
        }
    }

    func resultLines(width: CGFloat) -> Int {
        let font = NSFont.systemFont(ofSize: 13.5, weight: .medium)
        let r = (resultText as NSString).boundingRect(with: NSSize(width: width - 2 * Self.ear - 44, height: 2000),
                                                       options: [.usesLineFragmentOrigin], attributes: [.font: font])
        return min(4, max(1, Int(ceil(r.height / 17))))
    }

    /// Picks the state from everything we know, and springs the shape to it.
    func refresh() {
        let next: Island = {
            if expanded { return .expanded }
            if ringing != nil { return .alarm }
            if confirm != nil { return .confirm }
            if pttMode == "dictate" { return .dictating }
            if pttMode == "command" { return .listening }
            if Date() < musicPeekUntil, track != nil { return .musicCard }
            if Date() < resultUntil && !resultText.isEmpty { return .result }
            switch state {
            case "listening": return .listening
            case "dictating": return .dictating
            case "working": return .working
            case "transcribing", "thinking", "reading": return .thinking
            case "speaking": return resultText.isEmpty ? .thinking : .result
            default: break
            }
            if !timers.isEmpty { return .timer }
            if let t = track, t.playing || island == .musicCard && hoverIntent {
                return hoverIntent ? .musicCard : .music
            }
            if peek || dropTargeted { return .peek }
            return .idle
        }()
        guard next != island else { return }
        let a = size(for: island), b = size(for: next)
        let growing = b.width * b.height > a.width * a.height
        if next == .idle || next == .timer { DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) { [weak self] in self?.clearIfIdle() } }
        withAnimation(growing ? .spring(response: 0.46, dampingFraction: 0.72) : .spring(response: 0.36, dampingFraction: 0.92)) {
            island = next
        }
    }

    private func clearIfIdle() {
        guard island == .idle || island == .timer else { return }
        captionStable = ""; captionFresh = ""; status = ""
    }

    private func showResult(_ text: String, ok: Bool, badge: String = "", icon: String = "", seconds: Double? = nil) {
        resultText = text
        resultOK = ok
        resultBadge = badge
        resultIcon = icon
        let secs = seconds ?? min(12, 2.4 + Double(text.count) * 0.045)
        resultUntil = Date().addingTimeInterval(secs)
        if ok { successTick += 1; gaze.react(.happy, for: 1.2) } else { errorTick += 1; gaze.react(.sad, for: 1.5) }
        refresh()
        scheduleRefresh(after: secs + 0.05)
    }

    private func scheduleRefresh(after secs: Double) {
        islandWork?.cancel()
        let w = DispatchWorkItem { [weak self] in
            guard let self else { return }
            if self.hovering && self.island == .result {  // still reading it: wait
                self.resultUntil = Date().addingTimeInterval(1.5)
                self.scheduleRefresh(after: 1.55)
                return
            }
            self.refresh()
        }
        islandWork = w
        DispatchQueue.main.asyncAfter(deadline: .now() + secs, execute: w)
    }

    /// A new live caption: keep the words that didn't change, draw the new ones lighter, let them settle.
    private func setCaption(_ text: String) {
        let old = captionStable + captionFresh
        var common = text.commonPrefix(with: old).count
        if common < text.count, let space = text.prefix(common).lastIndex(of: " ") {  // whole words only
            common = text.distance(from: text.startIndex, to: space) + 1
        }
        captionStable = String(text.prefix(common))
        captionFresh = String(text.dropFirst(common))
        settleWork?.cancel()
        let w = DispatchWorkItem { [weak self] in
            guard let self else { return }
            withAnimation(.easeOut(duration: 0.35)) {
                self.captionStable += self.captionFresh
                self.captionFresh = ""
            }
        }
        settleWork = w
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.28, execute: w)
    }

    // MARK: now playing

    func setTrack(_ t: Track?, artwork art: NSImage?, keepArt: Bool = false) {
        track = t
        if t == nil { artwork = nil } else if !keepArt { artwork = art }
        refresh()
    }

    func setArtwork(_ image: NSImage?) {
        withAnimation(.easeOut(duration: 0.3)) {
            artwork = image
            if let image { artTint = NowPlaying.tint(of: image) }
        }
    }

    // MARK: dev preview

    /// Plays a scripted sequence of engine events through the UI, to check animations without a mic.
    /// Only reachable with ONYX_DEV=1 (see App.swift); nothing is executed.
    func preview(_ kind: String) {
        let steps: [(Double, [String: Any])]
        switch kind {
        case "voice":
            steps = [(0, ["type": "status", "state": "listening"]),
                     (0.5, ["type": "partial", "text": "Can you"]),
                     (0.9, ["type": "partial", "text": "Can you open Brave and"]),
                     (1.3, ["type": "partial", "text": "Can you open Brave and search up Avengers"]),
                     (1.7, ["type": "partial", "text": "Can you open Brave and search up Avengers Doomsday trailer in YouTube"]),
                     (2.2, ["type": "status", "state": "working", "detail": "Searching YouTube for Avengers Doomsday trailer in Brave"]),
                     (2.25, ["type": "plan", "steps": ["Searching YouTube for Avengers Doomsday trailer in Brave"]]),
                     (2.35, ["type": "answer", "text": "Searching YouTube for Avengers Doomsday trailer in Brave.", "ms": 41, "fast": true, "ok": true]),
                     (2.4, ["type": "status", "state": "idle"])]
        case "think":
            steps = [(0, ["type": "request", "text": "What's a good way to learn Swift in a month?", "source": "typed"]),
                     (0.1, ["type": "status", "state": "thinking"]),
                     (1.4, ["type": "tool", "phase": "start", "name": "read_webpage", "args": [:], "risk": 0]),
                     (2.6, ["type": "answer", "text": "Spend week one on the Swift tour and Hacking with Swift's 100 Days, build a small SwiftUI app in weeks two and three, and ship it to TestFlight in week four.", "ms": 2600, "ok": true]),
                     (2.7, ["type": "status", "state": "idle"])]
        case "timer":
            steps = [(0, ["type": "timer", "label": "Tea", "seconds": 65, "ends": Date().timeIntervalSince1970 + 65])]
        case "confirm":
            steps = [(0, ["type": "confirm", "id": "preview", "what": "send “On my way” to Mom", "why": "it sends a message"])]
        case "compose":  // the WhatsApp composer card, with made-up details
            steps = [(0, ["type": "confirm", "id": "preview", "what": "WhatsApp Alex", "why": "it sends a message",
                          "tool": "send_text_message", "composer": "whatsapp",
                          "args": ["to": "Alex Rao", "text": "Running 10 minutes late, see you at 6!"]])]
        case "clear":
            confirm = nil
            steps = []
        case "alarm":
            steps = [(0, ["type": "alarm", "id": "preview", "label": "Gym", "at": "7:00 AM"])]
        case "smile": gaze.tapped(); steps = []
        case "love": gaze.tapped(); gaze.tapped(); gaze.tapped(); steps = []
        case "sad": gaze.react(.sad, for: 2); steps = []
        case "up":  // worst case for the notch: looking straight up, eyes wide
            gaze.react(.surprised, for: 3)
            gaze.lookAt(NSPoint(x: 855, y: 5000), from: NSPoint(x: 855, y: 0))
            steps = []
        case "ptt":  // exercise the real talk-key path (mic on for 1.5 s), then cancel so nothing is sent
            pttDown("command")
            DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { [weak self] in self?.pttUp(cancel: true) }
            steps = []
        case "error":
            steps = [(0, ["type": "answer", "text": "Neither Spotify nor Music is running. Open one first.", "ms": 30, "fast": true, "ok": false])]
        case "dictate":
            steps = [(0, ["type": "status", "state": "dictating"]),
                     (0.6, ["type": "partial", "text": "Hey team, the launch"]),
                     (1.2, ["type": "partial", "text": "Hey team, the launch moved to Monday."]),
                     (1.7, ["type": "dictation", "text": "Hey team, the launch moved to Monday.", "ok": true]),
                     (1.75, ["type": "status", "state": "idle"])]
        default:
            steps = []
        }
        for (t, e) in steps {
            DispatchQueue.main.asyncAfter(deadline: .now() + t) { [weak self] in self?.handle(e) }
        }
    }

    // MARK: hold to talk

    /// A talk key went down: "command" (ask ONYX) or "dictate" (type into the front app).
    func pttDown(_ mode: String) {
        pttMode = mode
        gaze.react(.surprised, for: 0.45)
        captionStable = ""; captionFresh = ""; status = ""
        resultUntil = .distantPast
        audio.stopPlayback()
        refresh()
        // Wait a moment before opening the mic, so a shortcut like right-Cmd+C never touches it.
        let w = DispatchWorkItem { [weak self] in
            guard let self, self.pttMode == mode else { return }
            let begin = { [weak self] in
                guard let self, self.pttMode == mode else { return }
                self.backend?.send(["type": mode == "dictate" ? "dictate_start" : "ptt_start"])
            }
            // Starts the mic if needed (a running one, echo-cancelled or not, is reused).
            self.startAudio(echoCancel: false) { [weak self] ok in
                guard let self else { return }
                if ok && self.pttMode == nil && !self.handsFree {
                    // The user released the key while the device was still starting.
                    self.audio.stop()
                    self.backend?.send(["type": "audio_stopped"])
                } else if ok { begin() } else { self.pttMode = nil; self.refresh() }
            }
        }
        pttStartWork = w
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.12, execute: w)
    }

    func pttUp(cancel: Bool) {
        guard let mode = pttMode else { return }
        pttStartWork?.cancel()
        pttMode = nil
        if audio.running {
            backend?.send(["type": cancel ? "ptt_cancel" : (mode == "dictate" ? "dictate_end" : "ptt_end")])
        }
        if !cancel && captionStable.isEmpty && captionFresh.isEmpty { status = mode == "dictate" ? "Typing…" : "" }
        refresh()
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

    func expand(focus: Bool, why: String = "") {
        if !expanded { Log.write("expand \(why)") }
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
        captionStable = ""; captionFresh = ""; resultUntil = .distantPast
        if audio.running { backend?.send(["type": "listen"]); return }
        state = "listening"  // immediate feedback while the audio engine starts
        refresh()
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

    func alarm(snooze: Bool) {
        backend?.send(["type": snooze ? "alarm_snooze" : "alarm_stop"])
        ringing = nil
        gaze.react(snooze ? .sleepy : .happy, for: 1.2)
    }

    func reply(_ approve: Bool, edits: [String: String]? = nil) {
        guard let c = confirm else { return }
        var msg: [String: Any] = ["type": "confirm_reply", "id": c.id, "approve": approve]
        if approve, let edits, edits != c.args { msg["args"] = edits }
        backend?.send(msg)
        confirm = nil
    }

    func loadConnectors() { backend?.send(["type": "connectors"]) }

    func loadHub() { backend?.send(["type": "hub"]) }

    func setDictation(_ key: String, _ value: Any) {
        backend?.send(["type": "set_dictation", "key": key, "value": value])
    }

    func saveDictation() {
        setDictation("dictionary", dictation.dictionary)
        setDictation("replacements", dictation.replacements.map { ["from": $0.from, "to": $0.to] })
    }

    func setPref(_ key: String, _ value: String) { backend?.send(["type": "set_pref", "key": key, "value": value]) }

    func setConnector(_ id: String, _ on: Bool) {
        if let i = connectors.firstIndex(where: { $0.id == id }) { connectors[i].enabled = on }
        backend?.send(["type": "set_connector", "id": id, "value": on])
    }

    static let musicTools: Set<String> = ["play_song", "play_playlist", "play_another_by_artist", "favorite_song"]

    /// The app a tool works in, for its icon in the island and in tool chips. nil: no app icon.
    static func appPath(for tool: String) -> String? {
        switch tool {
        case "play_song", "play_playlist", "play_another_by_artist", "favorite_song", "control_music", "now_playing",
             "music_shuffle", "music_repeat", "music_seek":
            return "/System/Applications/Music.app"
        case "get_directions", "search_nearby", "show_on_map": return "/System/Applications/Maps.app"
        case "send_text_message": return "/Applications/WhatsApp.app"
        case "whatsapp_send", "whatsapp_draft":
            return FileManager.default.fileExists(atPath: "/Applications/WhatsApp.app") ? "/Applications/WhatsApp.app" : nil
        case "find_contact": return "/System/Applications/Contacts.app"
        case "write_note": return "/System/Applications/Notes.app"
        case "create_reminder", "list_reminders": return "/System/Applications/Reminders.app"
        case "create_event", "list_events": return "/System/Applications/Calendar.app"
        default: return nil
        }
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

    private var selectingRegion = false

    func selectRegion() {
        guard !selectingRegion, confirm == nil else { return }
        let file = FileManager.default.temporaryDirectory.appendingPathComponent("Screen selection-\(UUID().uuidString).png")
        let capture = Process()
        capture.executableURL = URL(fileURLWithPath: "/usr/sbin/screencapture")
        capture.arguments = ["-i", "-s", "-x", file.path]
        selectingRegion = true
        collapse()
        capture.terminationHandler = { [weak self] task in
            DispatchQueue.main.async {
                guard let self else { return }
                self.selectingRegion = false
                if task.terminationStatus == 0 && FileManager.default.fileExists(atPath: file.path) {
                    self.attach([file])
                } else {
                    self.expand(focus: true)
                    self.footnote = "No screen region captured."
                }
            }
        }
        do { try capture.run() } catch {
            selectingRegion = false
            expand(focus: true)
            footnote = error.localizedDescription
        }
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
            if state == "idle" { meter.level = 0; scheduleAutoCollapse() } else { cancelAutoCollapse() }
            if state == "teaching" { expand(focus: false) }
            if state == "working" && !detail.isEmpty { status = detail }
            if state == "thinking" && status.isEmpty { status = "Thinking…" }
            if state == "listening" && detail == "follow-up" { captionStable = ""; captionFresh = "" }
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
            captionStable = ""; captionFresh = ""; resultUntil = .distantPast
            gaze.react(.surprised, for: 0.5)
        case "level":
            meter.level = e["rms"] as? Double ?? 0
        case "heard":
            heard = str("text")
            if !heard.isEmpty { setCaption(heard) }
        case "partial":
            resultUntil = .distantPast
            setCaption(str("text"))
        case "alarm":
            ringing = (label: str("label"), at: str("at"))
            gaze.react(.surprised, for: 60)
        case "alarm_done":
            ringing = nil
            gaze.react(.neutral, for: 0.1)
        case "plan":
            status = (e["steps"] as? [String])?.first(where: { !$0.isEmpty }).map { $0 + "…" } ?? status
        case "dictation":
            let ok = e["ok"] as? Bool ?? false
            showResult(ok ? str("text") : str("error"), ok: ok, icon: ok ? "text.cursor" : "", seconds: ok ? 2.2 : 4)
        case "timer":
            let ends = Date(timeIntervalSince1970: e["ends"] as? Double ?? Date().timeIntervalSince1970)
            let t = LiveTimer(label: str("label"), ends: ends)
            timers.append(t)
            DispatchQueue.main.asyncAfter(deadline: .now() + max(0, ends.timeIntervalSinceNow)) { [weak self] in
                guard let self, self.timers.contains(t) else { return }
                self.timers.removeAll { $0 == t }
                let label = t.label == "Your timer" || t.label.isEmpty ? "Your timer" : "\(t.label) timer"
                self.showResult("\(label) is done", ok: true, icon: "bell.fill", seconds: 6)
            }
        case "request":
            if str("source") == "typed" || str("source") == "button" { setCaption(str("text")) }
            status = ""
            resultUntil = .distantPast
            turns.append(Turn(request: str("text"), source: str("source") == "ptt" ? "voice" : str("source"), files: pendingSent))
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
                activeTool = name
                if state != "working" { status = Self.describe(tool: name, args: e["args"] as? [String: Any] ?? [:]) }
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
            var args: [String: String] = [:]
            for (k, v) in e["args"] as? [String: Any] ?? [:] { args[k] = "\(v)" }
            confirm = ConfirmRequest(id: str("id"), what: str("what"), why: str("why"),
                                     tool: str("tool"), composer: str("composer"), args: args)  // shown in the island
        case "confirm_done":
            if confirm?.id == str("id") { confirm = nil }
        case "answer":
            let ms = e["ms"] as? Int ?? 0
            let steps = e["steps"] as? Int ?? 1
            let fast = e["fast"] as? Bool ?? false
            mutateCurrent {
                $0.answer = str("text")
                $0.status = "done"
                if fast { $0.footnote = "instant · \(ms) ms · no model" }
                else if ms > 0 { $0.footnote = String(format: "%.1fs · %d step%@", Double(ms) / 1000, steps, steps == 1 ? "" : "s") }
            }
            let badge = fast ? "⚡ \(max(1, ms)) ms" : (ms > 0 ? String(format: "%.1f s", Double(ms) / 1000) : "")
            let played = current?.tools.contains { Self.musicTools.contains($0.name) && $0.phase == "ok" } ?? false
            activeTool = ""
            if played && (e["ok"] as? Bool ?? true) && str("text").hasPrefix("Playing") {
                // Like a phone's Now Playing: the song's own card, tinted from its artwork, says it better than a caption.
                resultText = Self.plain(str("text")); resultUntil = .distantPast
                musicPeekUntil = Date().addingTimeInterval(6)
                successTick += 1; gaze.react(.happy, for: 1.2)
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { [weak self] in self?.refresh() }  // the new track's details
                scheduleRefresh(after: 6.05)
            } else {
                showResult(Self.plain(str("text")), ok: e["ok"] as? Bool ?? true, badge: badge)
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
            if str("source") == "ptt" && pttMode != nil && audio.running {
                // A new press arrived before the previous release was acknowledged.
                backend?.send(["type": "audio_ready", "aec": audio.echoCancelling])
                break
            }
            audio.stop()
            meter.mic = Array(repeating: 0, count: meter.mic.count)
            meter.out = Array(repeating: 0, count: meter.out.count)
            backend?.send(["type": "audio_stopped"])
        case "settings":
            handsFree = e["hands_free"] as? Bool ?? handsFree
            if handsFree && !audio.running { startAudio() }
            speak = e["speak"] as? Bool ?? speak
            screenOn = e["screen"] as? Bool ?? screenOn
            learning = e["learning"] as? Bool ?? learning
        case "teach":
            teachSteps = e["steps"] as? Int ?? teachSteps
        case "hub":
            hubStats = (e["stats"] as? [String: Any] ?? [:]).compactMapValues { ($0 as? NSNumber)?.intValue }
            hubHistory = (e["history"] as? [[String: Any]] ?? []).map { r in
                HubRow(ts: Date(timeIntervalSince1970: (r["ts"] as? NSNumber)?.doubleValue ?? 0),
                       kind: r["kind"] as? String ?? "agent", request: r["request"] as? String ?? "",
                       answer: r["answer"] as? String ?? "", ms: (r["ms"] as? NSNumber)?.intValue ?? 0,
                       fast: r["fast"] as? Bool ?? false, ok: r["ok"] as? Bool ?? true,
                       tools: r["tools"] as? [String] ?? [], app: r["app"] as? String ?? "")
            }
            if let d = e["dictation"] as? [String: Any] {
                var p = DictationProfile()
                p.polish = d["polish"] as? String ?? "light"
                p.styles = d["styles"] as? [String: String] ?? p.styles
                p.dictionary = d["dictionary"] as? [String] ?? []
                p.replacements = (d["replacements"] as? [[String: String]] ?? []).map { Replacement(from: $0["from"] ?? "", to: $0["to"] ?? "") }
                dictation = p
            }
            userName = str("user_name")
            mapsApp = str("maps_app").isEmpty ? "Apple Maps" : str("maps_app")
            browserName = str("browser")
            if let items = e["connectors"] { handle(["type": "connectors", "items": items]) }
        case "connectors":
            connectors = (e["items"] as? [[String: Any]] ?? []).map { c in
                let v = { (k: String) in c[k] as? String ?? "" }
                return ConnectorInfo(id: v("id"), name: v("name"), blurb: v("blurb"), symbol: v("symbol"), app: v("app"),
                                     enabled: c["enabled"] as? Bool ?? true, state: v("state"), detail: v("detail"))
            }
        case "error":
            errorText = str("message")
            mutateCurrent { if $0.status == "working" { $0.status = "error" } }
            if !ready { state = "error"; expand(focus: false) } else if !expanded { showResult(errorText, ok: false, seconds: 5) }
        default:
            break
        }
        if !["level", "delta", "play", "mic"].contains(kind) { refresh() }
    }

    /// Short human description of a tool call for the island ("Opening Safari…").
    static func describe(tool: String, args: [String: Any]) -> String {
        let a = { (k: String) in (args[k] as? String) ?? "" }
        switch tool {
        case "open_app": return "Opening \(a("name"))…"
        case "quit_app": return "Quitting \(a("name"))…"
        case "open_url": return "Opening \(a("url").replacingOccurrences(of: "https://", with: ""))…"
        case "search_web": return "Searching for \(a("query"))…"
        case "look_at_screen", "read_screen": return "Looking at your screen…"
        case "screen_history": return "Remembering your screen…"
        case "type_text", "type_into_app": return "Typing…"
        case "write_note": return "Writing the note…"
        case "click_element": return "Clicking \(a("label"))…"
        case "set_volume": return "Setting the volume…"
        case "get_weather": return "Checking the weather…"
        case "create_reminder": return "Adding the reminder…"
        case "create_event": return "Adding it to your calendar…"
        case "list_events": return "Checking your calendar…"
        case "read_attachment": return "Reading your file…"
        case "read_webpage": return "Reading the page…"
        case "get_browser_tab": return "Checking your browser…"
        case "now_playing": return "Checking what's playing…"
        case "control_music": return "Controlling the music…"
        case "remember": return "Remembering that…"
        case "recall": return "Thinking back…"
        default: return tool.replacingOccurrences(of: "_", with: " ").capitalized + "…"
        }
    }

    /// Answers can contain light Markdown; the island shows plain text.
    static func plain(_ s: String) -> String {
        var t = s.replacingOccurrences(of: "**", with: "").replacingOccurrences(of: "`", with: "")
        t = t.replacingOccurrences(of: "\n- ", with: "\n• ").replacingOccurrences(of: "\n* ", with: "\n• ")
        return t.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    @Published var uploads: [String: (String, String)] = [:]  // name -> (status, summary)
    private var pendingSent: [String] = []
    private var stallRestarts = 0

    private func mutateCurrent(_ change: (inout Turn) -> Void) {
        guard !turns.isEmpty else { return }
        change(&turns[turns.count - 1])
    }

    private func startAudio(echoCancel: Bool = true, then done: ((Bool) -> Void)? = nil) {
        // No early "already running" check here: engine operations are queued in order inside AudioIO,
        // so a stop that's still pending is honoured, and start() reports success at once if it's running.
        audio.onMic = { [weak self] data in
            self?.backend?.send(["type": "mic", "pcm": data.base64EncodedString()])
        }
        audio.onBands = { [weak self] mic, out in
            guard let self else { return }
            // Fast attack, slower decay: bars jump with each syllable and fall back smoothly.
            func blend(_ old: [Double], _ new: [Float]) -> [Double] {
                zip(old, new).map { o, n in Double(n) > o ? Double(n) : o * 0.82 + Double(n) * 0.18 }
            }
            let m = self.meter
            if let mic { m.mic = blend(m.mic, mic); m.level = m.mic.max() ?? 0 }
            if let out { m.out = blend(m.out, out) }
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
        audio.start(echoCancel: echoCancel) { [weak self] ok in
            guard let self else { return }
            if ok && self.audio.lastStartReused {
                done?(true)  // reused the running engine; the backend already knows
                return
            }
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
