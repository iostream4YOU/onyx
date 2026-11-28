import SwiftUI

struct ToolChip: Identifiable {
    let id = UUID()
    var name: String
    var detail: String
    var risk: Int
    var phase: String  // running | ok | failed | declined | blocked
    var ms: Int = 0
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
    @Published var request = ""
    @Published var source = ""
    @Published var answer = ""
    @Published var heard = ""
    @Published var tools: [ToolChip] = []
    @Published var confirm: ConfirmRequest?
    @Published var level: Double = 0
    @Published var handsFree = true
    @Published var speak = true
    @Published var screenOn = false
    @Published var input = ""
    @Published var errorText = ""
    @Published var stats = ""
    @Published var footnote = ""
    @Published var peek = false  // pointer is over the closed notch

    var notchSize = CGSize(width: 200, height: 32)
    var hasNotch = true
    var wantsFocus = false
    var hovering = false { didSet { if hovering { cancelAutoCollapse() } else if state == "idle" { scheduleAutoCollapse() } } }
    weak var backend: Backend?
    private var collapseWork: DispatchWorkItem?

    static let expandedSize = CGSize(width: 580, height: 360)
    static let ear: CGFloat = 14

    var busy: Bool { ["listening", "transcribing", "thinking", "speaking", "waiting"].contains(state) }
    var liveActivity: Bool { !expanded && busy }

    /// Size of the black shape: the notch itself, the notch with "wings" while working, or the full panel.
    var shapeSize: CGSize {
        if expanded { return CGSize(width: Self.expandedSize.width, height: Self.expandedSize.height) }
        if liveActivity { return CGSize(width: notchSize.width + 2 * 62, height: notchSize.height) }
        if peek { return CGSize(width: notchSize.width + 2 * 6 + 16, height: notchSize.height + 5) }
        return CGSize(width: notchSize.width + 2 * 6, height: notchSize.height)
    }

    var stateLabel: String {
        switch state {
        case "starting": return detail.isEmpty ? "Starting up" : detail
        case "listening": return "Listening…"
        case "transcribing": return "Got it…"
        case "thinking": return "Thinking…"
        case "waiting": return "Needs your OK"
        case "speaking": return "Speaking"
        case "error": return "Something went wrong"
        default: return ready ? "Ready" : detail
        }
    }

    // MARK: actions

    func toggle() { expanded ? collapse() : expand(focus: true) }

    func expand(focus: Bool) {
        Log.write("expand focus=\(focus) was=\(expanded)")
        cancelAutoCollapse()
        wantsFocus = focus
        if !expanded { expanded = true }
    }

    func collapse() {
        Log.write("collapse confirm=\(confirm != nil)")
        cancelAutoCollapse()
        guard confirm == nil else { return }  // never hide a pending approval
        expanded = false
    }

    func ask(_ text: String) {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else { return }
        backend?.send(["type": "ask", "text": t])
        input = ""
    }

    func submit() { ask(input) }
    func listen() { backend?.send(["type": "listen"]) }
    func undo() { backend?.send(["type": "undo"]) }
    func stopSpeaking() { backend?.send(["type": "stop"]) }

    func reply(_ approve: Bool) {
        guard let c = confirm else { return }
        backend?.send(["type": "confirm_reply", "id": c.id, "approve": approve])
        confirm = nil
    }

    func setToggle(_ key: String, _ value: Bool) {
        backend?.send(["type": "set", "key": key, "value": value])
    }

    // MARK: engine events

    func handle(_ e: [String: Any]) {
        let str = { (k: String) in e[k] as? String ?? "" }
        if str("type") != "level" && str("type") != "delta" { Log.write("event \(str("type")) \(str("state"))\(str("message"))") }
        switch str("type") {
        case "status":
            state = str("state")
            detail = str("detail")
            if state == "idle" { level = 0; scheduleAutoCollapse() } else { cancelAutoCollapse() }
        case "ready":
            ready = true
            handsFree = e["hands_free"] as? Bool ?? true
            speak = e["speak"] as? Bool ?? true
            let screen = str("screen")
            screenOn = screen == "live"
            stats = "\(str("model")) · \(e["tools"] as? Int ?? 0) tools · on-device"
            footnote = screenOn ? "" : "Screen: \(screen)"
        case "voice":
            if !str("status").hasPrefix("ready") { footnote = "Voice \(str("status"))" }
        case "wake":
            resetTurn()
            expand(focus: false)
        case "level":
            level = e["rms"] as? Double ?? 0
        case "heard":
            heard = str("text")
        case "request":
            resetTurn()
            request = str("text")
            source = str("source")
        case "delta":
            answer += str("text")
        case "retract":
            answer = ""
        case "tool":
            let name = str("name")
            if str("phase") == "start" {
                let args = (e["args"] as? [String: Any] ?? [:]).values.compactMap { v -> String? in
                    let s = "\(v)"; return s.isEmpty ? nil : String(s.prefix(28))
                }.joined(separator: ", ")
                tools.append(ToolChip(name: name, detail: args, risk: e["risk"] as? Int ?? 0, phase: "running"))
            } else if let i = tools.lastIndex(where: { $0.name == name && $0.phase == "running" }) {
                let decision = str("decision")
                tools[i].ms = e["ms"] as? Int ?? 0
                tools[i].phase = decision == "declined" ? "declined" : decision == "deny" ? "blocked" : ((e["ok"] as? Bool ?? false) ? "ok" : "failed")
            }
        case "confirm":
            confirm = ConfirmRequest(id: str("id"), what: str("what"), why: str("why"))
            expand(focus: false)
        case "confirm_done":
            if confirm?.id == str("id") { confirm = nil }
        case "answer":
            answer = str("text")
            let ms = e["ms"] as? Int ?? 0
            if ms > 0 { footnote = String(format: "%.1fs · %d step%@", Double(ms) / 1000, e["steps"] as? Int ?? 1, (e["steps"] as? Int ?? 1) == 1 ? "" : "s") }
        case "settings":
            handsFree = e["hands_free"] as? Bool ?? handsFree
            speak = e["speak"] as? Bool ?? speak
            screenOn = e["screen"] as? Bool ?? screenOn
        case "error":
            errorText = str("message")
            if !ready { state = "error"; expand(focus: false) }
        default:
            break
        }
    }

    private func resetTurn() {
        request = ""; answer = ""; heard = ""; tools = []; errorText = ""; footnote = ""
    }

    // MARK: auto-collapse

    func scheduleAutoCollapse() {
        guard expanded else { return }
        cancelAutoCollapse()
        let work = DispatchWorkItem { [weak self] in
            guard let self, self.expanded, !self.hovering, self.confirm == nil,
                  self.input.isEmpty, self.state == "idle", !self.answer.isEmpty else { return }
            Log.write("auto-collapse")
            self.expanded = false
        }
        collapseWork = work
        DispatchQueue.main.asyncAfter(deadline: .now() + 10, execute: work)
    }

    func cancelAutoCollapse() {
        collapseWork?.cancel()
        collapseWork = nil
    }
}
