import AppKit
import ServiceManagement
import SwiftUI

// MARK: - The Hub window
//
// The notch is for doing; the Hub is for looking back and setting things up: your stats, everything
// ONYX did, how dictation writes, what the agent may do, connected apps, and shortcuts.

final class HubController: NSObject, NSWindowDelegate {
    private var window: NSWindow?
    private let model: OnyxModel

    init(model: OnyxModel) { self.model = model }

    func show(page: HubPage = .home) {
        model.loadHub()
        if window == nil {
            let w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 980, height: 660),
                             styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                             backing: .buffered, defer: false)
            w.titlebarAppearsTransparent = true
            w.titleVisibility = .hidden
            w.isMovableByWindowBackground = true
            w.appearance = NSAppearance(named: .darkAqua)
            w.minSize = NSSize(width: 820, height: 540)
            w.isReleasedWhenClosed = false
            w.delegate = self
            w.center()
            w.setFrameAutosaveName("ONYX Hub")
            window = w
        }
        window?.contentView = NSHostingView(rootView: HubView(model: model, page: page))
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
    }
}

enum HubPage: String, CaseIterable, Identifiable {
    case home = "Home", history = "History", dictation = "Dictation", agent = "Agent", apps = "Apps", settings = "Settings"
    var id: String { rawValue }
    var symbol: String {
        switch self {
        case .home: return "house.fill"
        case .history: return "clock.arrow.circlepath"
        case .dictation: return "text.cursor"
        case .agent: return "sparkles"
        case .apps: return "square.grid.2x2.fill"
        case .settings: return "gearshape.fill"
        }
    }
}

private let hubAccent = Color(red: 0.42, green: 0.62, blue: 1)
private let hubCard = Color.white.opacity(0.055)

struct HubView: View {
    @ObservedObject var model: OnyxModel
    private let pageState: State<HubPage>
    private var page: HubPage { get { pageState.wrappedValue } nonmutating set { pageState.wrappedValue = newValue } }

    init(model: OnyxModel, page: HubPage = .home) {
        self.model = model
        self.pageState = State(initialValue: page)
    }

    var body: some View {
        HStack(spacing: 0) {
            sidebar
            Divider().overlay(Color.white.opacity(0.06))
            ScrollView {
                Group {
                    switch page {
                    case .home: HubHome(model: model, go: { page = $0 })
                    case .history: HubHistory(model: model)
                    case .dictation: HubDictation(model: model)
                    case .agent: HubAgent(model: model)
                    case .apps: HubApps(model: model)
                    case .settings: HubSettings(model: model)
                    }
                }
                .padding(.horizontal, 34).padding(.top, 44).padding(.bottom, 30)
                .frame(maxWidth: 780, alignment: .leading)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .id(page)
        }
        .background(
            LinearGradient(colors: [Color(red: 0.07, green: 0.07, blue: 0.09), Color(red: 0.04, green: 0.04, blue: 0.05)],
                           startPoint: .top, endPoint: .bottom)
        )
        .foregroundStyle(.white)
        .onAppear { model.loadHub() }
    }

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Eyes(gaze: model.gaze, meter: model.meter, state: "idle", height: 14)
                    .frame(width: 30, height: 22)
                    .padding(6)
                    .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(.black))
                Text("ONYX").font(.system(size: 15, weight: .heavy, design: .rounded)).tracking(3)
            }
            .padding(.top, 38).padding(.bottom, 18).padding(.leading, 6)
            ForEach(HubPage.allCases) { p in
                Button { withAnimation(.snappy(duration: 0.2)) { page = p } } label: {
                    HStack(spacing: 10) {
                        Image(systemName: p.symbol).font(.system(size: 13, weight: .semibold)).frame(width: 18)
                        Text(p.rawValue).font(.system(size: 13, weight: .medium))
                        Spacer()
                    }
                    .padding(.horizontal, 10).padding(.vertical, 7)
                    .background(RoundedRectangle(cornerRadius: 8, style: .continuous)
                        .fill(page == p ? Color.white.opacity(0.1) : .clear))
                    .foregroundStyle(page == p ? .white : .white.opacity(0.62))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
            Spacer()
            HStack(spacing: 6) {
                Circle().fill(model.ready ? Color.green : Color.orange).frame(width: 7, height: 7)
                Text(model.ready ? "On this Mac · \(model.stateLabel)" : model.detail)
                    .font(.system(size: 11)).foregroundStyle(.white.opacity(0.5)).lineLimit(1)
            }
            .padding(.leading, 8).padding(.bottom, 14)
        }
        .padding(.horizontal, 12)
        .frame(width: 210)
        .background(Color.black.opacity(0.25))
    }
}

// MARK: - Building blocks

struct HubTitle: View {
    var title: String
    var subtitle: String
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.system(size: 26, weight: .bold, design: .rounded))
            Text(subtitle).font(.system(size: 13)).foregroundStyle(.white.opacity(0.55))
        }
        .padding(.bottom, 18)
    }
}

struct HubSection<Content: View>: View {
    var title: String
    var caption: String = ""
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.system(size: 15, weight: .semibold))
                if !caption.isEmpty { Text(caption).font(.system(size: 12)).foregroundStyle(.white.opacity(0.5)) }
            }
            content
        }
        .padding(.bottom, 22)
    }
}

struct KeyCap: View {
    var label: String
    var body: some View {
        Text(label)
            .font(.system(size: 11.5, weight: .semibold, design: .rounded))
            .padding(.horizontal, 7).padding(.vertical, 3)
            .background(RoundedRectangle(cornerRadius: 5, style: .continuous).fill(Color.white.opacity(0.12)))
            .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).stroke(Color.white.opacity(0.18), lineWidth: 0.6))
    }
}

private func card<C: View>(@ViewBuilder _ c: () -> C) -> some View {
    c()
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(hubCard))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).stroke(Color.white.opacity(0.06), lineWidth: 0.7))
}

private func relative(_ d: Date) -> String {
    let f = RelativeDateTimeFormatter()
    f.unitsStyle = .short
    return f.localizedString(for: d, relativeTo: Date())
}

// MARK: - Home

struct HubHome: View {
    @ObservedObject var model: OnyxModel
    var go: (HubPage) -> Void

    private var greeting: String {
        let h = Calendar.current.component(.hour, from: Date())
        let part = h < 5 ? "Hello" : h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening"
        let name = model.userName.split(separator: " ").first.map(String.init) ?? ""
        return name.isEmpty ? part : "\(part), \(name)"
    }

    var body: some View {
        let s = model.hubStats
        VStack(alignment: .leading, spacing: 0) {
            HubTitle(title: greeting, subtitle: "Your voice agent lives in the notch. Everything runs on this Mac.")
            HStack(spacing: 12) {
                mode(symbol: "sparkles", title: "Agent", detail: "Ask, open, play, send, find. Instant commands run in milliseconds.",
                     keys: ["right ⌘"], tint: hubAccent)
                mode(symbol: "text.cursor", title: "Dictation", detail: "Speak and clean text appears in any app, in your style.",
                     keys: ["right ⌥"], tint: .mint)
            }
            .padding(.bottom, 22)
            HubSection(title: "Your ONYX") {
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 12), count: 4), spacing: 12) {
                    stat("\(s["requests"] ?? 0)", "requests", "\(s["today"] ?? 0) today")
                    stat("\(s["instant_share"] ?? 0)%", "instant", "median \(s["instant_ms"] ?? 0) ms")
                    stat("\(s["words"] ?? 0)", "words dictated", "≈ \(s["minutes_saved"] ?? 0) min saved")
                    stat(String(format: "%.1f s", Double(s["model_ms"] ?? 0) / 1000), "model answers", "median, on-device")
                }
            }
            HubSection(title: "Recent") {
                if model.hubHistory.isEmpty {
                    Text("Nothing yet. Hold right ⌘ and say “play Blinding Lights”.").font(.system(size: 12.5))
                        .foregroundStyle(.white.opacity(0.5))
                }
                ForEach(model.hubHistory.prefix(5)) { r in HistoryRow(row: r, model: model) }
                if model.hubHistory.count > 5 {
                    Button("See all history") { go(.history) }.buttonStyle(.link)
                }
            }
        }
    }

    private func mode(symbol: String, title: String, detail: String, keys: [String], tint: Color) -> some View {
        card {
            VStack(alignment: .leading, spacing: 10) {
                HStack {
                    Image(systemName: symbol).font(.system(size: 15, weight: .bold)).foregroundStyle(tint)
                        .frame(width: 30, height: 30).background(Circle().fill(tint.opacity(0.16)))
                    Text(title).font(.system(size: 15, weight: .semibold))
                    Spacer()
                    HStack(spacing: 4) { Text("Hold").font(.system(size: 11)).foregroundStyle(.white.opacity(0.5)); ForEach(keys, id: \.self) { KeyCap(label: $0) } }
                }
                Text(detail).font(.system(size: 12.5)).foregroundStyle(.white.opacity(0.62)).fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func stat(_ value: String, _ label: String, _ note: String) -> some View {
        card {
            VStack(alignment: .leading, spacing: 3) {
                Text(value).font(.system(size: 24, weight: .bold, design: .rounded)).monospacedDigit()
                Text(label).font(.system(size: 12, weight: .medium)).foregroundStyle(.white.opacity(0.75))
                Text(note).font(.system(size: 11)).foregroundStyle(.white.opacity(0.42))
            }
        }
    }
}

// MARK: - History

struct HistoryRow: View {
    var row: HubRow
    @ObservedObject var model: OnyxModel
    private let hoverState = State<Bool>(initialValue: false)
    private var hover: Bool { get { hoverState.wrappedValue } nonmutating set { hoverState.wrappedValue = newValue } }

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            Image(systemName: row.kind == "dictation" ? "text.cursor" : (row.fast ? "bolt.fill" : "sparkles"))
                .font(.system(size: 12, weight: .bold))
                .foregroundStyle(row.kind == "dictation" ? Color.mint : (row.fast ? Color.yellow : hubAccent))
                .frame(width: 26, height: 26)
                .background(Circle().fill(Color.white.opacity(0.07)))
            VStack(alignment: .leading, spacing: 3) {
                Text(row.kind == "dictation" ? row.answer : row.request).font(.system(size: 13, weight: .medium)).lineLimit(2)
                if row.kind == "agent" && !row.answer.isEmpty {
                    Text(row.answer).font(.system(size: 12)).foregroundStyle(.white.opacity(0.55)).lineLimit(2)
                }
                HStack(spacing: 6) {
                    Text(relative(row.ts))
                    if !row.app.isEmpty { Text("· \(row.app)") }
                    if row.ms > 0 { Text("· \(row.ms < 1000 ? "\(row.ms) ms" : String(format: "%.1f s", Double(row.ms) / 1000))") }
                    if row.fast && row.kind == "agent" { Text("· instant") }
                    if !row.ok { Text("· didn't finish").foregroundStyle(.orange) }
                }
                .font(.system(size: 10.5)).foregroundStyle(.white.opacity(0.38))
            }
            Spacer()
            HStack(spacing: 6) {
                Button { copy(row.kind == "dictation" ? row.answer : row.answer.isEmpty ? row.request : row.answer) } label: {
                    Image(systemName: "doc.on.doc")
                }.help("Copy")
                if row.kind == "agent" {
                    Button { model.ask(row.request) } label: { Image(systemName: "arrow.clockwise") }.help("Ask again")
                }
            }
            .buttonStyle(.plain).font(.system(size: 12)).foregroundStyle(.white.opacity(0.6))
            .opacity(hover ? 1 : 0)
        }
        .padding(.vertical, 8).padding(.horizontal, 10)
        .background(RoundedRectangle(cornerRadius: 10).fill(hover ? Color.white.opacity(0.05) : .clear))
        .onHover { hover = $0 }
    }

    private func copy(_ s: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(s, forType: .string)
    }
}

struct HubHistory: View {
    @ObservedObject var model: OnyxModel
    private let queryState = State<String>(initialValue: "")
    private var query: String { get { queryState.wrappedValue } nonmutating set { queryState.wrappedValue = newValue } }
    private let filterState = State<String>(initialValue: "All")
    private var filter: String { get { filterState.wrappedValue } nonmutating set { filterState.wrappedValue = newValue } }

    var body: some View {
        let rows = model.hubHistory.filter { r in
            (filter == "All" || (filter == "Agent" && r.kind == "agent") || (filter == "Dictation" && r.kind == "dictation"))
                && (query.isEmpty || r.request.localizedCaseInsensitiveContains(query) || r.answer.localizedCaseInsensitiveContains(query))
        }
        VStack(alignment: .leading, spacing: 0) {
            HubTitle(title: "History", subtitle: "Everything ONYX did and everything you dictated. Stored only on this Mac.")
            HStack(spacing: 10) {
                HStack {
                    Image(systemName: "magnifyingglass").foregroundStyle(.white.opacity(0.45))
                    TextField("Search", text: queryState.projectedValue).textFieldStyle(.plain)
                }
                .padding(.horizontal, 10).padding(.vertical, 7)
                .background(RoundedRectangle(cornerRadius: 9).fill(Color.white.opacity(0.07)))
                Picker("", selection: filterState.projectedValue) {
                    ForEach(["All", "Agent", "Dictation"], id: \.self) { Text($0) }
                }
                .pickerStyle(.segmented).labelsHidden().frame(width: 240)
                Button { model.loadHub() } label: { Image(systemName: "arrow.clockwise") }.buttonStyle(.plain).help("Refresh")
            }
            .padding(.bottom, 14)
            if rows.isEmpty {
                Text(query.isEmpty ? "Nothing here yet." : "No matches.").foregroundStyle(.white.opacity(0.5)).padding(.top, 20)
            }
            LazyVStack(alignment: .leading, spacing: 2) {
                ForEach(rows) { HistoryRow(row: $0, model: model) }
            }
        }
    }
}

// MARK: - Dictation

struct HubDictation: View {
    @ObservedObject var model: OnyxModel
    private let newWordState = State<String>(initialValue: "")
    private var newWord: String { get { newWordState.wrappedValue } nonmutating set { newWordState.wrappedValue = newValue } }
    private let newFromState = State<String>(initialValue: "")
    private var newFrom: String { get { newFromState.wrappedValue } nonmutating set { newFromState.wrappedValue = newValue } }
    private let newToState = State<String>(initialValue: "")
    private var newTo: String { get { newToState.wrappedValue } nonmutating set { newToState.wrappedValue = newValue } }

    private let levels: [(id: String, title: String, detail: String, example: String)] = [
        ("none", "None", "Exactly what you said.", "um so we launch monday, actually make that tuesday"),
        ("light", "Light", "Fillers out, corrections applied, punctuation in. Instant.", "So we launch Tuesday."),
        ("polished", "Polished", "Light, then the local model tidies grammar and flow.", "We're launching on Tuesday."),
    ]
    private let places: [(id: String, title: String, apps: String)] = [
        ("personal", "Personal chats", "Messages, WhatsApp, Telegram"), ("work", "Work chats", "Slack, Teams, Notion"),
        ("email", "Email", "Mail, Outlook, Gmail in your browser"), ("other", "Everything else", "Notes, docs, text fields"),
    ]
    private let styles: [(id: String, title: String)] = [("formal", "Formal"), ("casual", "Casual"), ("very_casual", "Very casual"), ("excited", "Excited")]

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HubTitle(title: "Dictation", subtitle: "Hold right ⌥ and speak. This is how ONYX writes it down.")
            HubSection(title: "Polish", caption: "How much ONYX cleans up what you say.") {
                HStack(spacing: 10) {
                    ForEach(levels, id: \.id) { l in
                        Button { model.dictation.polish = l.id; model.setDictation("polish", l.id) } label: {
                            VStack(alignment: .leading, spacing: 6) {
                                HStack {
                                    Text(l.title).font(.system(size: 13.5, weight: .semibold))
                                    Spacer()
                                    Image(systemName: model.dictation.polish == l.id ? "checkmark.circle.fill" : "circle")
                                        .foregroundStyle(model.dictation.polish == l.id ? hubAccent : .white.opacity(0.3))
                                }
                                Text(l.detail).font(.system(size: 11.5)).foregroundStyle(.white.opacity(0.55))
                                    .fixedSize(horizontal: false, vertical: true)
                                Text("“\(l.example)”").font(.system(size: 11.5, design: .serif)).italic()
                                    .foregroundStyle(.white.opacity(0.8)).padding(.top, 2)
                            }
                            .padding(12)
                            .frame(maxWidth: .infinity, minHeight: 120, alignment: .topLeading)
                            .background(RoundedRectangle(cornerRadius: 12).fill(model.dictation.polish == l.id ? hubAccent.opacity(0.14) : hubCard))
                            .overlay(RoundedRectangle(cornerRadius: 12).stroke(model.dictation.polish == l.id ? hubAccent.opacity(0.6) : .white.opacity(0.06)))
                        }
                        .buttonStyle(.plain)
                    }
                }
            }
            HubSection(title: "Writing style", caption: "ONYX matches the tone to the app you're typing in.") {
                VStack(spacing: 8) {
                    ForEach(places, id: \.id) { p in
                        card {
                            HStack(spacing: 14) {
                                VStack(alignment: .leading, spacing: 2) {
                                    Text(p.title).font(.system(size: 13, weight: .semibold))
                                    Text(p.apps).font(.system(size: 11)).foregroundStyle(.white.opacity(0.45))
                                }
                                .frame(width: 170, alignment: .leading)
                                Picker("", selection: Binding(
                                    get: { model.dictation.styles[p.id] ?? "formal" },
                                    set: { v in model.dictation.styles[p.id] = v; model.setDictation("styles", [p.id: v]) })) {
                                    ForEach(styles, id: \.id) { Text($0.title).tag($0.id) }
                                }
                                .pickerStyle(.segmented).labelsHidden()
                                bubble(model.dictation.styles[p.id] ?? "formal")
                            }
                        }
                    }
                }
            }
            HubSection(title: "Dictionary", caption: "Names and terms ONYX should always spell your way.") {
                FlowLayout(spacing: 6) {
                    ForEach(model.dictation.dictionary, id: \.self) { w in
                        HStack(spacing: 5) {
                            Text(w).font(.system(size: 12, weight: .medium))
                            Button { model.dictation.dictionary.removeAll { $0 == w }; model.saveDictation() } label: {
                                Image(systemName: "xmark").font(.system(size: 8, weight: .bold))
                            }.buttonStyle(.plain).foregroundStyle(.white.opacity(0.5))
                        }
                        .padding(.horizontal, 10).padding(.vertical, 5)
                        .background(Capsule().fill(Color.white.opacity(0.09)))
                    }
                    TextField("Add a word…", text: newWordState.projectedValue)
                        .textFieldStyle(.plain).font(.system(size: 12)).frame(width: 140)
                        .padding(.horizontal, 10).padding(.vertical, 5)
                        .background(Capsule().stroke(Color.white.opacity(0.18), style: StrokeStyle(lineWidth: 1, dash: [3])))
                        .onSubmit(addWord)
                }
            }
            HubSection(title: "Replacements", caption: "Say a phrase, get your text. “my portfolio link” → rishi.dev") {
                VStack(spacing: 6) {
                    ForEach(model.dictation.replacements) { r in
                        HStack {
                            Text(r.from).font(.system(size: 12.5, weight: .medium))
                            Image(systemName: "arrow.right").font(.system(size: 10)).foregroundStyle(.white.opacity(0.4))
                            Text(r.to).font(.system(size: 12.5)).foregroundStyle(.white.opacity(0.75)).lineLimit(1)
                            Spacer()
                            Button { model.dictation.replacements.removeAll { $0.id == r.id }; model.saveDictation() } label: {
                                Image(systemName: "trash")
                            }.buttonStyle(.plain).foregroundStyle(.white.opacity(0.5))
                        }
                        .padding(.horizontal, 12).padding(.vertical, 8)
                        .background(RoundedRectangle(cornerRadius: 9).fill(hubCard))
                    }
                    HStack(spacing: 8) {
                        TextField("When I say…", text: newFromState.projectedValue).textFieldStyle(.roundedBorder)
                        Image(systemName: "arrow.right").foregroundStyle(.white.opacity(0.4))
                        TextField("type this", text: newToState.projectedValue).textFieldStyle(.roundedBorder)
                        Button("Add", action: addReplacement).disabled(newFrom.trimmingCharacters(in: .whitespaces).isEmpty || newTo.isEmpty)
                    }
                }
            }
        }
    }

    private func bubble(_ style: String) -> some View {
        let text: String = {
            switch style {
            case "casual": return "Sounds good, see you at 6"
            case "very_casual": return "sounds good see you at 6"
            case "excited": return "Sounds good, see you at 6!"
            default: return "Sounds good, see you at 6."
            }
        }()
        return Text(text).font(.system(size: 11.5))
            .padding(.horizontal, 10).padding(.vertical, 6)
            .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color(red: 0.2, green: 0.5, blue: 1)))
            .frame(width: 190, alignment: .trailing)
    }

    private func addWord() {
        let w = newWord.trimmingCharacters(in: .whitespaces)
        guard !w.isEmpty, !model.dictation.dictionary.contains(w) else { newWord = ""; return }
        model.dictation.dictionary.append(w)
        model.saveDictation()
        newWord = ""
    }

    private func addReplacement() {
        model.dictation.replacements.append(Replacement(from: newFrom.trimmingCharacters(in: .whitespaces), to: newTo))
        model.saveDictation()
        newFrom = ""; newTo = ""
    }
}

// MARK: - Agent

struct HubAgent: View {
    @ObservedObject var model: OnyxModel
    private let nameState = State<String>(initialValue: "")
    private var name: String { get { nameState.wrappedValue } nonmutating set { nameState.wrappedValue = newValue } }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HubTitle(title: "Agent", subtitle: "Hold right ⌘ and talk. The language model and voice run on this Mac.")
            HubSection(title: "Voice") {
                card {
                    VStack(spacing: 12) {
                        toggle("Speak replies", "ONYX answers out loud in its own voice.", model.speak) { model.setToggle("speak", $0) }
                        Divider().overlay(Color.white.opacity(0.06))
                        toggle("Listen for “Onyx”", "Say its name instead of holding a key.", model.handsFree) { model.setToggle("hands_free", $0) }
                    }
                }
            }
            HubSection(title: "Awareness") {
                card {
                    VStack(spacing: 12) {
                        toggle("See my screen live", "Answer questions about what's on screen without asking first.", model.screenOn) { model.setToggle("screen", $0) }
                        Divider().overlay(Color.white.opacity(0.06))
                        toggle("Learn from my requests", "Fine-tunes ONYX on your own requests. Stays on this Mac.", model.learning) { model.setToggle("learning", $0) }
                    }
                }
            }
            HubSection(title: "About you", caption: "Used to greet you and to sign emails.") {
                HStack {
                    TextField("Your name", text: nameState.projectedValue).textFieldStyle(.roundedBorder).frame(maxWidth: 280)
                        .onSubmit { model.setPref("user_name", name) }
                    Button("Save") { model.setPref("user_name", name) }.disabled(name == model.userName)
                }
            }
            HubSection(title: "Try saying", caption: "These run instantly, without the model.") {
                FlowLayout(spacing: 6) {
                    ForEach(["Play Blinding Lights", "Any new emails?", "Directions to the airport", "Text Mom, I'm on my way",
                             "Set a timer for 10 minutes", "Brightness 40", "Shuffle on", "Find coffee near me",
                             "Open Brave and search YouTube for lo-fi", "Wake me up at 7 am"], id: \.self) { ex in
                        Button { model.ask(ex) } label: {
                            Text(ex).font(.system(size: 12))
                                .padding(.horizontal, 10).padding(.vertical, 6)
                                .background(Capsule().fill(Color.white.opacity(0.08)))
                        }.buttonStyle(.plain)
                    }
                }
            }
        }
        .onAppear { name = model.userName }
        .onChange(of: model.userName) { _, v in name = v }
    }

    private func toggle(_ title: String, _ detail: String, _ on: Bool, _ set: @escaping (Bool) -> Void) -> some View {
        HStack {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.system(size: 13, weight: .medium))
                Text(detail).font(.system(size: 11.5)).foregroundStyle(.white.opacity(0.5))
            }
            Spacer()
            Toggle(title, isOn: Binding(get: { on }, set: set)).labelsHidden().toggleStyle(.switch)
        }
    }
}

// MARK: - Apps

struct HubApps: View {
    @ObservedObject var model: OnyxModel
    private let examples: [String: [String]] = [
        "gmail": ["Any new emails?", "Send a mail to alex@example.com saying we meet on Sunday"],
        "music": ["Play Blinding Lights", "Play my favourites playlist", "Shuffle on", "I love this song"],
        "maps": ["Directions to the airport", "Find coffee near me"],
        "whatsapp": ["Text Mom, I'm on my way", "WhatsApp Rahul saying running late"],
    ]

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HubTitle(title: "Apps", subtitle: "Apps ONYX can work with. Turn any off and ONYX won't touch it.")
            VStack(spacing: 10) {
                ForEach(model.connectors) { c in
                    ConnectorRow(info: c, examples: examples[c.id] ?? [], choose: { model.ask($0) }) { model.setConnector(c.id, $0) }
                }
            }
            .padding(.bottom, 22)
            HubSection(title: "Maps opens in") {
                Picker("", selection: Binding(get: { model.mapsApp }, set: { model.mapsApp = $0; model.setPref("maps_app", $0) })) {
                    Text("Apple Maps").tag("Apple Maps")
                    Text("Google Maps").tag("Google Maps")
                }
                .pickerStyle(.segmented).labelsHidden().frame(width: 260)
            }
            HubSection(title: "Before anything is sent") {
                Text("Emails, texts and WhatsApp messages always open in an editable card in the notch first. Nothing leaves your Mac until you press Send or say “send it”.")
                    .font(.system(size: 12.5)).foregroundStyle(.white.opacity(0.6)).fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

// MARK: - Settings

struct HubSettings: View {
    @ObservedObject var model: OnyxModel
    private let atLoginState = State<Bool>(initialValue: SMAppService.mainApp.status == .enabled)
    private var atLogin: Bool { get { atLoginState.wrappedValue } nonmutating set { atLoginState.wrappedValue = newValue } }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HubTitle(title: "Settings", subtitle: "Shortcuts, startup and where your data lives.")
            HubSection(title: "Shortcuts") {
                card {
                    VStack(spacing: 10) {
                        shortcut("Talk to ONYX", ["Hold", "right ⌘"])
                        shortcut("Dictate into any app", ["Hold", "right ⌥"])
                        shortcut("Open the panel", ["Click the notch"])
                        shortcut("Send a draft from the composer", ["⌘", "Return"])
                        shortcut("Close the panel", ["Esc"])
                    }
                }
            }
            HubSection(title: "General") {
                card {
                    VStack(spacing: 12) {
                        HStack {
                            Text("Open ONYX at login").font(.system(size: 13, weight: .medium))
                            Spacer()
                            Toggle("Open at login", isOn: Binding(get: { atLogin }, set: { v in
                                do { if v { try SMAppService.mainApp.register() } else { try SMAppService.mainApp.unregister() } } catch {}
                                atLogin = SMAppService.mainApp.status == .enabled
                            })).labelsHidden().toggleStyle(.switch)
                        }
                        Divider().overlay(Color.white.opacity(0.06))
                        HStack {
                            Text("Browser").font(.system(size: 13, weight: .medium))
                            Spacer()
                            Text(model.browserName).foregroundStyle(.white.opacity(0.6))
                        }
                    }
                }
            }
            HubSection(title: "Privacy", caption: "Your voice, screen and requests are processed on this Mac.") {
                card {
                    VStack(alignment: .leading, spacing: 8) {
                        Text("History, settings and your dictionary are stored in ~/.onyx. Gmail talks to Google directly with your own sign-in; Apple Music and Maps use Apple's apps.")
                            .font(.system(size: 12.5)).foregroundStyle(.white.opacity(0.65)).fixedSize(horizontal: false, vertical: true)
                        Button("Show in Finder") {
                            NSWorkspace.shared.activateFileViewerSelecting([FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".onyx")])
                        }
                    }
                }
            }
            Text(model.stats).font(.system(size: 11)).foregroundStyle(.white.opacity(0.35))
        }
    }

    private func shortcut(_ title: String, _ keys: [String]) -> some View {
        HStack {
            Text(title).font(.system(size: 13))
            Spacer()
            HStack(spacing: 4) {
                ForEach(keys, id: \.self) { k in
                    if k == "Hold" || k == "Click the notch" { Text(k).font(.system(size: 11.5)).foregroundStyle(.white.opacity(0.5)) } else { KeyCap(label: k) }
                }
            }
        }
    }
}
