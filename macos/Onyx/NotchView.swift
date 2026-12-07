import SwiftUI

// MARK: - Shape

/// The notch silhouette: flush with the top of the screen, small outward "ears" where it meets
/// the menu bar, and rounded bottom corners. Animates smoothly between notch and panel.
struct NotchShape: Shape {
    var topRadius: CGFloat
    var bottomRadius: CGFloat
    /// true leaves out the top edge (along the screen's top), for strokes that trace the outline.
    var open: Bool = false

    var animatableData: AnimatablePair<CGFloat, CGFloat> {
        get { AnimatablePair(topRadius, bottomRadius) }
        set { topRadius = newValue.first; bottomRadius = newValue.second }
    }

    func path(in r: CGRect) -> Path {
        let t = min(topRadius, r.width / 4)
        let b = max(0, min(bottomRadius, r.height - t, (r.width - 2 * t) / 2))
        var p = Path()
        p.move(to: CGPoint(x: r.minX, y: r.minY))
        p.addQuadCurve(to: CGPoint(x: r.minX + t, y: r.minY + t), control: CGPoint(x: r.minX + t, y: r.minY))
        p.addLine(to: CGPoint(x: r.minX + t, y: r.maxY - b))
        p.addQuadCurve(to: CGPoint(x: r.minX + t + b, y: r.maxY), control: CGPoint(x: r.minX + t, y: r.maxY))
        p.addLine(to: CGPoint(x: r.maxX - t - b, y: r.maxY))
        p.addQuadCurve(to: CGPoint(x: r.maxX - t, y: r.maxY - b), control: CGPoint(x: r.maxX - t, y: r.maxY))
        p.addLine(to: CGPoint(x: r.maxX - t, y: r.minY + t))
        p.addQuadCurve(to: CGPoint(x: r.maxX, y: r.minY), control: CGPoint(x: r.maxX - t, y: r.minY))
        if !open { p.closeSubpath() }
        return p
    }
}

// MARK: - Root

struct NotchView: View {
    @ObservedObject var model: OnyxModel

    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    var body: some View {
        let size = model.shapeSize
        let island = model.island
        let compact = island != .idle && island != .peek && island != .expanded
        let top: CGFloat = island == .expanded ? OnyxModel.ear : (compact ? 10 : 6)
        let bottom: CGFloat = island == .expanded ? 28 : (compact ? (island == .timer || island == .music ? 12 : 22) : 10)
        ZStack(alignment: .top) {
            // Glow behind the shape while the model is thinking.
            // Always present so it grows with the shape; paused and invisible unless the model is thinking.
            EdgeGlow(top: top, bottom: bottom, colors: [Color(red: 0.25, green: 0.85, blue: 1), Color(red: 0.55, green: 0.4, blue: 1),
                                                       Color(red: 1, green: 0.35, blue: 0.75), Color(red: 1, green: 0.7, blue: 0.3)],
                     active: !reduceMotion && [.thinking, .listening, .dictating].contains(island))
                .frame(width: size.width, height: size.height)
            let shape = NotchShape(topRadius: top, bottomRadius: bottom)
            Group {
                if island == .idle || reduceTransparency {
                    shape.fill(Color.black)
                } else if #available(macOS 26.0, *) {
                    Color.clear.glassEffect(.regular.tint(.black.opacity(0.56)), in: shape)
                } else {
                    shape.fill(.ultraThinMaterial).overlay(shape.fill(.black.opacity(0.52)))
                }
            }
                .overlay {
                    if island != .idle {
                        NotchShape(topRadius: top, bottomRadius: bottom, open: true)
                            .stroke(LinearGradient(colors: [.white.opacity(0.08), .cyan.opacity(0.40), .white.opacity(0.18)],
                                                   startPoint: .topLeading, endPoint: .bottomTrailing), lineWidth: 0.9)
                    }
                }
                .overlay {
                    // The music card takes on the cover's colour, softly, from the bottom.
                    if island == .musicCard {
                        NotchShape(topRadius: top, bottomRadius: bottom)
                            .fill(LinearGradient(colors: [.clear, model.artTint.opacity(0.28)], startPoint: .top, endPoint: .bottom))
                            .transition(.opacity)
                    }
                }
                .frame(width: size.width, height: size.height)
                .shadow(color: island == .expanded || compact ? .black.opacity(0.45) : Color(red: 0.4, green: 0.6, blue: 1).opacity(island == .peek ? 0.55 : 0),
                        radius: island == .expanded ? 18 : (compact ? 10 : 6), y: island == .expanded ? 8 : 3)


            Group {
                if island == .expanded {
                    ExpandedView(model: model)
                        .frame(width: size.width - 2 * OnyxModel.ear - 36, height: size.height - model.notchSize.height - 18)
                        .padding(.top, model.notchSize.height + 4)
                        .transition(.asymmetric(insertion: .opacity.animation(.easeOut(duration: 0.25).delay(0.12)),
                                                removal: .opacity.animation(.easeIn(duration: 0.1))))
                } else if island == .idle || island == .peek {
                    IdleFace(model: model)
                        .frame(width: size.width, height: size.height)
                        .contentShape(Rectangle())
                        .onTapGesture { model.expand(focus: true, why: "notch tap") }
                        .transition(.opacity.animation(.easeOut(duration: 0.2)))
                } else if compact {
                    CompactIsland(model: model)
                        .frame(width: size.width, height: size.height, alignment: .top)
                        .transition(.asymmetric(insertion: .opacity.animation(.easeOut(duration: 0.22).delay(0.08)),
                                                removal: .opacity.animation(.easeIn(duration: 0.12))))
                        .onTapGesture {
                            if ![.music, .musicCard, .alarm, .confirm].contains(island) { model.expand(focus: true, why: "island tap") }
                        }
                }
            }
            .frame(width: size.width, height: size.height, alignment: .top)
            .clipShape(NotchShape(topRadius: top, bottomRadius: bottom))

            GazeHearts(gaze: model.gaze)
                .offset(x: 0, y: model.notchSize.height + OnyxModel.chin / 2)
                .frame(width: 0, height: 0)
                .frame(maxWidth: .infinity)

            // A comet runs around the edge when something finishes (green), or a timer rings (orange).
            TraceRing(tick: model.successTick, top: top, bottom: bottom,
                      color: model.resultIcon == "bell.fill" ? .orange : Color(red: 0.35, green: 0.95, blue: 0.6))
                .frame(width: size.width, height: size.height)
        }
        .keyframeAnimator(initialValue: 0.0, trigger: model.errorTick) { content, x in
            content.offset(x: x)
        } keyframes: { _ in
            KeyframeTrack {
                CubicKeyframe(-9, duration: 0.06)
                CubicKeyframe(8, duration: 0.08)
                CubicKeyframe(-6, duration: 0.08)
                CubicKeyframe(4, duration: 0.07)
                CubicKeyframe(-2, duration: 0.06)
                CubicKeyframe(0, duration: 0.08)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .preferredColorScheme(.dark)
    }
}

// MARK: - Orb

/// ONYX's "face": a glowing orb that idles softly, spins while thinking, and pulses with your voice.
struct Orb: View {
    var state: String
    var level: Double
    var size: CGFloat = 22

    var body: some View {
        TimelineView(.animation) { tl in
            let t = tl.date.timeIntervalSinceReferenceDate
            let spin = state == "thinking" || state == "transcribing" ? t * 220 : t * 30
            let pulse: Double = {
                switch state {
                case "listening": return 1 + min(0.45, level * 0.9)
                case "speaking": return 1 + min(0.3, level * 0.5)
                case "waiting": return 1 + 0.06 * sin(t * 4)
                default: return 1 + 0.03 * sin(t * 1.6)
                }
            }()
            ZStack {
                Circle()
                    .fill(AngularGradient(colors: palette + [palette[0]], center: .center, angle: .degrees(spin)))
                    .blur(radius: size * 0.18)
                    .opacity(0.85)
                Circle()
                    .fill(AngularGradient(colors: palette + [palette[0]], center: .center, angle: .degrees(-spin * 0.7)))
                    .padding(size * 0.12)
                Circle()
                    .fill(RadialGradient(colors: [.white.opacity(0.85), .clear], center: .init(x: 0.35, y: 0.3),
                                         startRadius: 0, endRadius: size * 0.45))
                    .padding(size * 0.12)
            }
            .frame(width: size, height: size)
            .scaleEffect(pulse)
        }
    }

    private var palette: [Color] {
        switch state {
        case "waiting": return [.yellow, .orange, .pink]
        case "error": return [.red, .orange, .red]
        case "starting": return [.gray, .white.opacity(0.6), .gray]
        default: return [Color(red: 0.25, green: 0.85, blue: 1), Color(red: 0.55, green: 0.4, blue: 1), Color(red: 1, green: 0.35, blue: 0.75)]
        }
    }
}

/// Voice bars driven by a real frequency spectrum: your voice while listening, ONYX's while it speaks.
struct Waveform: View {
    var state: String
    var level: Double
    var bars = 5
    var bands: [Double] = []

    var body: some View {
        let values = sample(bands, bars)
        HStack(spacing: 2.5) {
            ForEach(0..<bars, id: \.self) { i in
                Capsule()
                    .fill(LinearGradient(colors: [Color(red: 0.25, green: 0.85, blue: 1), Color(red: 1, green: 0.35, blue: 0.75)],
                                         startPoint: .bottom, endPoint: .top))
                    .frame(width: 3, height: 3 + 17 * values[i])
            }
        }
        .frame(height: 20)
        .animation(.easeOut(duration: 0.08), value: values)
    }

    /// Resample the spectrum to the number of bars (centre bands weighted, like a voice meter).
    private func sample(_ b: [Double], _ count: Int) -> [Double] {
        guard !b.isEmpty else { return Array(repeating: state == "thinking" ? 0.15 : 0.05, count: count) }
        return (0..<count).map { i in
            let pos = Double(i) / Double(max(1, count - 1)) * Double(b.count - 1)
            let lo = Int(pos), hi = min(b.count - 1, lo + 1), f = pos - Double(lo)
            return min(1, b[lo] * (1 - f) + b[hi] * f)
        }
    }
}

// MARK: - Expanded panel

struct ExpandedView: View {
    @ObservedObject var model: OnyxModel
    @FocusState private var focused: Bool
    private let browsing = State(initialValue: false)

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Header(model: model, browsing: browsing.projectedValue)
            Divider().overlay(Color.white.opacity(0.08))
            if model.state == "teaching" {
                TeachBanner(model: model).transition(.move(edge: .top).combined(with: .opacity))
            }
            if browsing.wrappedValue && model.confirm == nil {
                ActionLibrary(model: model) { example in
                    model.input = example
                    browsing.wrappedValue = false
                    focused = true
                }
            } else {
                Conversation(model: model)
            }
            if let c = model.confirm {
                Group {
                    if c.composer.isEmpty {
                        ConfirmCard(request: c, model: model)
                    } else {
                        ComposerCard(request: c, model: model).id(c.id)
                            .padding(12)
                            .background(RoundedRectangle(cornerRadius: 14).fill(Color.white.opacity(0.05)))
                    }
                }
                .transition(.move(edge: .bottom).combined(with: .opacity))
            }
            if !model.pending.isEmpty {
                PendingAttachments(model: model).transition(.opacity)
            }
            InputBar(model: model, focused: $focused)
        }
        .foregroundStyle(.white)
        .animation(.easeOut(duration: 0.2), value: model.confirm?.id)
        .animation(.easeOut(duration: 0.2), value: model.pending)
        .animation(.easeOut(duration: 0.2), value: model.state)
        .overlay {
            if model.dropTargeted {
                RoundedRectangle(cornerRadius: 18)
                    .strokeBorder(style: StrokeStyle(lineWidth: 2, dash: [6, 5]))
                    .foregroundStyle(Color(red: 0.35, green: 0.85, blue: 1))
                    .background(RoundedRectangle(cornerRadius: 18).fill(Color.black.opacity(0.75)))
                    .overlay(Label("Drop to attach", systemImage: "doc.badge.plus").font(.system(size: 15, weight: .semibold)))
            }
        }
        .onDrop(of: [.fileURL], isTargeted: $model.dropTargeted) { providers in
            for p in providers {
                _ = p.loadObject(ofClass: URL.self) { url, _ in
                    if let url { DispatchQueue.main.async { model.attach([url]) } }
                }
            }
            return true
        }
        .onAppear { if model.wantsFocus { DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) { focused = true } } }
        .onChange(of: model.expanded) { _, open in if open && model.wantsFocus { focused = true } }
    }
}

struct Header: View {
    @ObservedObject var model: OnyxModel
    @Binding var browsing: Bool

    var body: some View {
        HStack(spacing: 8) {
            Eyes(gaze: model.gaze, meter: model.meter, state: model.state, height: 16)
                .frame(width: 34, height: 26)
            VStack(alignment: .leading, spacing: 1) {
                Text("ONYX").font(.system(size: 13, weight: .heavy, design: .rounded)).tracking(3)
                Text(model.stateLabel).font(.system(size: 11)).foregroundStyle(.white.opacity(0.55)).lineLimit(1)
            }
            Spacer()
            IconToggle(symbolOn: "square.grid.2x2.fill", symbolOff: "square.grid.2x2", on: browsing,
                       help: "Apps and actions") { browsing.toggle() }
            IconToggle(symbolOn: "waveform.circle.fill", symbolOff: "waveform.circle", on: model.handsFree,
                       help: model.handsFree ? "Listening for “Onyx” (click to stop)" : "Wake word off (click to listen for “Onyx”)") {
                model.setToggle("hands_free", !model.handsFree)
            }
            IconToggle(symbolOn: "speaker.wave.2.fill", symbolOff: "speaker.slash.fill", on: model.speak,
                       help: model.speak ? "Spoken replies on" : "Spoken replies off") {
                model.setToggle("speak", !model.speak)
            }
            IconToggle(symbolOn: "eye.fill", symbolOff: "eye.slash.fill", on: model.screenOn,
                       help: model.screenOn ? "Seeing your screen live" : "Not looking at your screen") {
                model.setToggle("screen", !model.screenOn)
            }
            IconToggle(symbolOn: "brain.head.profile.fill", symbolOff: "brain.head.profile", on: model.learning,
                       help: model.learning ? "Learning from your requests (stays on this Mac)" : "Self-learning off") {
                model.setToggle("learning", !model.learning)
            }
            IconToggle(symbolOn: "record.circle.fill", symbolOff: "record.circle", on: model.state == "teaching",
                       help: model.state == "teaching" ? "Stop and save the skill" : "Teach ONYX a task by doing it once") {
                model.teach(model.state != "teaching")
            }
            IconButton(symbol: "macwindow", help: "Open the Hub: history, dictation, apps, settings (⌘,)") {
                model.collapse(); model.openHub?()
            }
            IconButton(symbol: "arrow.uturn.backward", help: "Undo ONYX's last change") { model.undo() }
            IconButton(symbol: "trash", help: "Clear the conversation (⌘K)") { model.clearConversation() }
            IconButton(symbol: "xmark", help: "Close (Esc)") { model.collapse() }
        }
    }
}

struct IconToggle: View {
    var symbolOn: String, symbolOff: String, on: Bool, help: String
    var action: () -> Void
    private let hover = State(initialValue: false)
    var body: some View {
        Button(action: action) {
            Image(systemName: on ? symbolOn : symbolOff)
                .font(.system(size: 14, weight: .medium))
                .foregroundStyle(on ? Color(red: 0.35, green: 0.85, blue: 1) : .white.opacity(hover.wrappedValue ? 0.7 : 0.35))
                .frame(width: 24, height: 24)
                .background(Circle().fill(Color.white.opacity(hover.wrappedValue ? 0.08 : 0)))
        }
        .buttonStyle(.plain)
        .onHover { hover.wrappedValue = $0 }
        .help(help)
    }
}

struct IconButton: View {
    var symbol: String, help: String
    var action: () -> Void
    private let hover = State(initialValue: false)
    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(.white.opacity(hover.wrappedValue ? 0.9 : 0.55))
                .frame(width: 24, height: 24)
                .background(Circle().fill(Color.white.opacity(hover.wrappedValue ? 0.14 : 0.07)))
        }
        .buttonStyle(.plain)
        .onHover { hover.wrappedValue = $0 }
        .help(help)
    }
}

struct TeachBanner: View {
    @ObservedObject var model: OnyxModel
    var body: some View {
        HStack(spacing: 10) {
            Circle().fill(Color.red).frame(width: 9, height: 9)
            VStack(alignment: .leading, spacing: 1) {
                Text("Watching you work").font(.system(size: 13, weight: .semibold))
                Text("Do the task once. Say “Onyx, done” or press Save.").font(.system(size: 11)).foregroundStyle(.white.opacity(0.55))
            }
            Spacer()
            Text("\(model.teachSteps) steps").font(.system(size: 11, design: .monospaced)).foregroundStyle(.white.opacity(0.6))
            Button("Save skill") { model.teach(false) }
                .buttonStyle(.plain).font(.system(size: 12, weight: .bold)).foregroundStyle(.black)
                .padding(.horizontal, 12).padding(.vertical, 6).background(Capsule().fill(Color.white))
        }
        .padding(10)
        .background(RoundedRectangle(cornerRadius: 12).fill(Color.red.opacity(0.12)))
        .overlay(RoundedRectangle(cornerRadius: 12).stroke(Color.red.opacity(0.4), lineWidth: 1))
    }
}

struct Conversation: View {
    @ObservedObject var model: OnyxModel
    private let suggestions = ["What's on my screen?", "Summarize this PDF", "What's on my calendar today?", "Search the best ramen in Tokyo on Brave"]

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView(.vertical, showsIndicators: false) {
                VStack(alignment: .leading, spacing: 14) {
                    if !model.ready {
                        Label(model.errorText.isEmpty ? "\(model.stateLabel)…" : model.errorText,
                              systemImage: model.errorText.isEmpty ? "hourglass" : "exclamationmark.triangle.fill")
                            .font(.system(size: 13)).foregroundStyle(.white.opacity(0.7))
                    } else if model.turns.isEmpty && model.state != "listening" {
                        Text(model.duplex ? "Say “Onyx…” (and talk over it any time), type, drop a file, or try:"
                                          : "Say “Onyx…”, type, drop a file, or try:")
                            .font(.system(size: 13)).foregroundStyle(.white.opacity(0.5))
                        FlowRow(items: suggestions) { s in
                            ChipButton(title: s) { model.ask(s) }
                        }
                    }
                    ForEach(model.turns) { turn in
                        TurnView(turn: turn, live: turn.id == model.current?.id, model: model)
                    }
                    if model.state == "reading" {
                        ForEach(Array(model.uploads.keys.sorted()), id: \.self) { name in
                            Label("\(name) · \(model.uploads[name]?.0 ?? "")", systemImage: "doc.text.magnifyingglass")
                                .font(.system(size: 12)).foregroundStyle(.white.opacity(0.6))
                        }
                    }
                    if model.state == "listening" {
                        HStack(spacing: 10) {
                            LiveWaveform(meter: model.meter, speaking: false, bars: 13)
                            Text(model.heard.isEmpty ? "Listening…" : model.heard)
                                .font(.system(size: 13)).foregroundStyle(.white.opacity(0.6))
                        }
                    }
                    if !model.errorText.isEmpty && model.ready {
                        Label(model.errorText, systemImage: "exclamationmark.triangle.fill")
                            .font(.system(size: 12)).foregroundStyle(.orange)
                    }
                    Color.clear.frame(height: 1).id("end")
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .onChange(of: model.current?.answer) { proxy.scrollTo("end", anchor: .bottom) }
            .onChange(of: model.turns.count) { withAnimation { proxy.scrollTo("end", anchor: .bottom) } }
            .onChange(of: model.current?.tools.count) { proxy.scrollTo("end", anchor: .bottom) }
        }
        .frame(maxHeight: .infinity, alignment: .top)
    }
}

struct TurnView: View {
    var turn: Turn
    var live: Bool
    @ObservedObject var model: OnyxModel
    private let hover = State(initialValue: false)
    private let copied = State(initialValue: false)

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack(alignment: .top, spacing: 8) {
                Image(systemName: turn.source == "voice" ? "mic.fill" : "keyboard")
                    .font(.system(size: 11)).foregroundStyle(.white.opacity(0.4)).padding(.top, 2)
                Text(turn.request).font(.system(size: 13, weight: .medium)).foregroundStyle(.white.opacity(0.75))
                    .textSelection(.enabled)
            }
            if !turn.files.isEmpty {
                FlowRow(items: turn.files) { name in
                    Label(name, systemImage: "paperclip").font(.system(size: 11)).foregroundStyle(.white.opacity(0.6))
                        .padding(.horizontal, 8).padding(.vertical, 3).background(Capsule().fill(Color.white.opacity(0.07)))
                }
            }
            if !turn.tools.isEmpty {
                FlowRow(items: turn.tools) { ToolChipView(chip: $0) }
            }
            if !turn.answer.isEmpty {
                HStack(alignment: .top, spacing: 6) {
                    Text(turn.answer)
                        .font(.system(size: live ? 15 : 14))
                        .foregroundStyle(.white.opacity(live ? 1 : 0.8))
                        .lineSpacing(2)
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                    if hover.wrappedValue && turn.status == "done" {
                        Button {
                            NSPasteboard.general.clearContents()
                            NSPasteboard.general.setString(turn.answer, forType: .string)
                            copied.wrappedValue = true
                            DispatchQueue.main.asyncAfter(deadline: .now() + 1.2) { copied.wrappedValue = false }
                        } label: {
                            Image(systemName: copied.wrappedValue ? "checkmark" : "doc.on.doc").font(.system(size: 11))
                                .foregroundStyle(.white.opacity(0.6))
                        }.buttonStyle(.plain).help("Copy")
                    }
                }
            } else if turn.status == "working" && live && model.state == "thinking" {
                ThinkingDots()
            }
            if turn.status == "stopped" {
                Label("Stopped: you started talking", systemImage: "hand.raised").font(.system(size: 11)).foregroundStyle(.white.opacity(0.45))
            } else if !turn.footnote.isEmpty && hover.wrappedValue {
                Text(turn.footnote).font(.system(size: 10)).foregroundStyle(.white.opacity(0.35))
            }
        }
        .onHover { hover.wrappedValue = $0 }
        .padding(.bottom, 2)
    }
}

struct ChipButton: View {
    var title: String
    var action: () -> Void
    private let hover = State(initialValue: false)
    var body: some View {
        Button(action: action) {
            Text(title).font(.system(size: 12)).padding(.horizontal, 10).padding(.vertical, 5)
                .background(Capsule().fill(Color.white.opacity(hover.wrappedValue ? 0.15 : 0.08)))
        }
        .buttonStyle(.plain)
        .onHover { hover.wrappedValue = $0 }
    }
}

struct ToolChipView: View {
    var chip: ToolChip
    var body: some View {
        HStack(spacing: 5) {
            Group {
                switch chip.phase {
                case "running": ProgressView().controlSize(.mini).scaleEffect(0.6).frame(width: 10, height: 10)
                case "ok": Image(systemName: "checkmark").foregroundStyle(.green)
                case "declined": Image(systemName: "hand.raised.fill").foregroundStyle(.yellow)
                case "blocked": Image(systemName: "lock.fill").foregroundStyle(.red)
                default: Image(systemName: "xmark").foregroundStyle(.red)
                }
            }
            .font(.system(size: 9, weight: .bold))
            if let path = OnyxModel.appPath(for: chip.name) {
                AppIcon(path: path, size: 14)
            } else if chip.name.hasPrefix("gmail") || chip.name == "compose_gmail_in_brave" {
                GmailBadge(size: 14)
            }
            Text(chip.name.replacingOccurrences(of: "_", with: " ")).font(.system(size: 11, weight: .semibold))
            if !chip.detail.isEmpty {
                Text(chip.detail).font(.system(size: 11)).foregroundStyle(.white.opacity(0.5)).lineLimit(1)
            }
            if chip.ms > 0 { Text("\(chip.ms) ms").font(.system(size: 10)).foregroundStyle(.white.opacity(0.35)) }
        }
        .padding(.horizontal, 8).padding(.vertical, 4)
        .background(Capsule().fill(tint.opacity(0.16)))
        .overlay(Capsule().stroke(tint.opacity(0.35), lineWidth: 0.5))
    }

    private var tint: Color { chip.risk >= 2 ? .yellow : chip.risk == 1 ? Color(red: 0.3, green: 0.8, blue: 1) : .white }
}

struct PendingAttachments: View {
    @ObservedObject var model: OnyxModel
    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                ForEach(model.pending) { a in
                    HStack(spacing: 6) {
                        Thumbnail(path: a.path, isImage: a.isImage).frame(width: 26, height: 26)
                        Text(a.name).font(.system(size: 11, weight: .medium)).lineLimit(1).frame(maxWidth: 150, alignment: .leading)
                        Button { model.removePending(a) } label: {
                            Image(systemName: "xmark.circle.fill").font(.system(size: 12)).foregroundStyle(.white.opacity(0.5))
                        }.buttonStyle(.plain).help("Remove")
                    }
                    .padding(.leading, 4).padding(.trailing, 8).padding(.vertical, 4)
                    .background(RoundedRectangle(cornerRadius: 10).fill(Color.white.opacity(0.08)))
                }
            }
        }
    }
}

struct Thumbnail: View {
    var path: String
    var isImage: Bool
    var body: some View {
        let image: NSImage = (isImage ? NSImage(contentsOfFile: path) : nil) ?? NSWorkspace.shared.icon(forFile: path)
        Image(nsImage: image).resizable().aspectRatio(contentMode: isImage ? .fill : .fit)
            .clipShape(RoundedRectangle(cornerRadius: 6))
    }
}

struct ConfirmCard: View {
    var request: ConfirmRequest
    @ObservedObject var model: OnyxModel

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            Image(systemName: "hand.raised.fill").font(.system(size: 18)).foregroundStyle(.yellow)
            VStack(alignment: .leading, spacing: 2) {
                Text("Allow ONYX to \(request.what)?").font(.system(size: 13, weight: .semibold)).lineLimit(3)
                Text("Asking because \(request.why). You can also say yes or no.")
                    .font(.system(size: 11)).foregroundStyle(.white.opacity(0.5)).lineLimit(2)
            }
            Spacer(minLength: 8)
            Button("Deny") { model.reply(false) }
                .buttonStyle(.plain).font(.system(size: 12, weight: .semibold))
                .padding(.horizontal, 12).padding(.vertical, 6)
                .background(Capsule().fill(Color.white.opacity(0.12)))
                .keyboardShortcut(.cancelAction)
            Button("Allow") { model.reply(true) }
                .buttonStyle(.plain).font(.system(size: 12, weight: .bold)).foregroundStyle(.black)
                .padding(.horizontal, 14).padding(.vertical, 6)
                .background(Capsule().fill(Color.yellow))
        }
        .padding(12)
        .background(RoundedRectangle(cornerRadius: 14).fill(Color.yellow.opacity(0.1)))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(Color.yellow.opacity(0.45), lineWidth: 1))
    }
}

struct InputBar: View {
    @ObservedObject var model: OnyxModel
    var focused: FocusState<Bool>.Binding

    var body: some View {
        HStack(spacing: 10) {
            IconButton(symbol: "viewfinder", help: "Drag over a screen region to attach it") { model.selectRegion() }
                .disabled(!model.ready || model.confirm != nil)
            Button { model.choose() } label: {
                Image(systemName: "plus").font(.system(size: 13, weight: .bold)).foregroundStyle(.white.opacity(0.8))
                    .frame(width: 26, height: 26).background(Circle().fill(Color.white.opacity(0.1)))
            }
            .buttonStyle(.plain)
            .help("Attach a PDF, image or document (or drag it here, or paste with ⌘V)")
            .disabled(!model.ready)
            TextField(model.pending.isEmpty ? "Ask ONYX anything…" : "Ask about the attached file…", text: $model.input)
                .textFieldStyle(.plain)
                .font(.system(size: 14))
                .focused(focused)
                .onSubmit { model.submit() }
                .disabled(!model.ready)
            if model.state == "speaking" {
                IconButton(symbol: "stop.fill", help: "Stop talking (or just start talking)") { model.stopSpeaking() }
            }
            Button { model.input.isEmpty && model.pending.isEmpty ? model.listen() : model.submit() } label: {
                Image(systemName: model.input.isEmpty && model.pending.isEmpty
                      ? (model.state == "listening" ? "waveform" : "mic.fill") : "arrow.up")
                    .font(.system(size: 13, weight: .bold))
                    .foregroundStyle(model.state == "listening" || !(model.input.isEmpty && model.pending.isEmpty) ? .black : .white)
                    .frame(width: 30, height: 30)
                    .background(Circle().fill(model.state == "listening" || !(model.input.isEmpty && model.pending.isEmpty)
                                              ? Color(red: 0.35, green: 0.85, blue: 1) : Color.white.opacity(0.12)))
            }
            .buttonStyle(.plain)
            .disabled(!model.ready)
            .help(model.input.isEmpty && model.pending.isEmpty ? "Talk to ONYX" : "Send (Return)")
        }
        .padding(.horizontal, 10).padding(.vertical, 6)
        .background(RoundedRectangle(cornerRadius: 16).fill(Color.white.opacity(0.07)))
        .overlay(alignment: .bottomTrailing) {
            if !model.footnote.isEmpty || !model.stats.isEmpty {
                Text(model.footnote.isEmpty ? model.stats : model.footnote)
                    .font(.system(size: 9)).foregroundStyle(.white.opacity(0.3))
                    .offset(y: 13).padding(.trailing, 6)
            }
        }
    }
}

struct ThinkingDots: View {
    var body: some View {
        TimelineView(.animation) { tl in
            let t = tl.date.timeIntervalSinceReferenceDate
            HStack(spacing: 5) {
                ForEach(0..<3, id: \.self) { i in
                    Circle().fill(Color.white.opacity(0.6)).frame(width: 6, height: 6)
                        .opacity(0.3 + 0.7 * max(0, sin(t * 5 - Double(i) * 0.7)))
                }
            }
        }
    }
}

/// Lays items out left to right, wrapping onto new lines.
struct FlowRow<Item, Content: View>: View {
    var items: [Item]
    var content: (Item) -> Content

    var body: some View {
        FlowLayout(spacing: 6) {
            ForEach(Array(items.enumerated()), id: \.offset) { _, item in content(item) }
        }
    }
}

struct FlowLayout: Layout {
    var spacing: CGFloat = 6

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        let width = proposal.width ?? 500
        var x: CGFloat = 0, y: CGFloat = 0, rowH: CGFloat = 0
        for v in subviews {
            let s = v.sizeThatFits(.unspecified)
            if x > 0 && x + s.width > width { x = 0; y += rowH + spacing; rowH = 0 }
            x += s.width + spacing
            rowH = max(rowH, s.height)
        }
        return CGSize(width: width, height: y + rowH)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        var x = bounds.minX, y = bounds.minY, rowH: CGFloat = 0
        for v in subviews {
            let s = v.sizeThatFits(.unspecified)
            if x > bounds.minX && x + s.width > bounds.maxX { x = bounds.minX; y += rowH + spacing; rowH = 0 }
            v.place(at: CGPoint(x: x, y: y), proposal: ProposedViewSize(s))
            x += s.width + spacing
            rowH = max(rowH, s.height)
        }
    }
}
