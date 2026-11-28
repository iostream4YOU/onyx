import SwiftUI

// MARK: - Shape

/// The notch silhouette: flush with the top of the screen, small outward "ears" where it meets
/// the menu bar, and rounded bottom corners. Animates smoothly between notch and panel.
struct NotchShape: Shape {
    var topRadius: CGFloat
    var bottomRadius: CGFloat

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
        p.closeSubpath()
        return p
    }
}

// MARK: - Root

struct NotchView: View {
    @ObservedObject var model: OnyxModel

    var body: some View {
        let size = model.shapeSize
        ZStack(alignment: .top) {
            NotchShape(topRadius: model.expanded ? OnyxModel.ear : 6, bottomRadius: model.expanded ? 28 : 10)
                .fill(Color.black)
                .frame(width: size.width, height: size.height)
                .shadow(color: model.expanded ? .black.opacity(0.5) : Color(red: 0.4, green: 0.6, blue: 1).opacity(model.peek ? 0.55 : 0), radius: model.expanded ? 16 : 6, y: model.expanded ? 8 : 2)
                .opacity(model.hasNotch || model.expanded || model.liveActivity ? 1 : 0)

            if model.expanded {
                ExpandedView(model: model)
                    .frame(width: size.width - 2 * OnyxModel.ear - 36, height: size.height - model.notchSize.height - 18)
                    .padding(.top, model.notchSize.height + 4)
                    .transition(.asymmetric(insertion: .opacity.animation(.easeOut(duration: 0.25).delay(0.12)),
                                            removal: .opacity.animation(.easeIn(duration: 0.1))))
            } else if model.liveActivity {
                LiveActivity(model: model)
                    .frame(width: size.width - 28, height: model.notchSize.height)
                    .transition(.opacity)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .onHover { model.hovering = $0 }
        .animation(.spring(response: 0.42, dampingFraction: 0.78), value: model.expanded)
        .animation(.spring(response: 0.35, dampingFraction: 0.85), value: model.liveActivity)
        .animation(.spring(response: 0.25, dampingFraction: 0.7), value: model.peek)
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
                case "speaking": return 1 + 0.08 * sin(t * 9)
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

/// Small animated bars: the mic level while listening, a lively wave while speaking.
struct Waveform: View {
    var state: String
    var level: Double
    var bars = 5

    var body: some View {
        TimelineView(.animation) { tl in
            let t = tl.date.timeIntervalSinceReferenceDate
            HStack(spacing: 2.5) {
                ForEach(0..<bars, id: \.self) { i in
                    let phase = t * 8 + Double(i) * 0.9
                    let amp: Double = state == "listening" ? max(0.15, level) : state == "speaking" ? 0.55 : 0.18
                    Capsule()
                        .fill(LinearGradient(colors: [Color(red: 0.25, green: 0.85, blue: 1), Color(red: 1, green: 0.35, blue: 0.75)],
                                             startPoint: .bottom, endPoint: .top))
                        .frame(width: 3, height: 4 + 12 * amp * (0.55 + 0.45 * sin(phase)))
                }
            }
            .frame(height: 18)
        }
    }
}

// MARK: - Collapsed "live activity"

/// While ONYX works with the panel closed, small wings grow out either side of the notch.
struct LiveActivity: View {
    @ObservedObject var model: OnyxModel

    var body: some View {
        HStack {
            Orb(state: model.state, level: model.level, size: 16).padding(.leading, 6)
            Spacer()
            if model.state == "thinking" || model.state == "transcribing" {
                ProgressView().controlSize(.small).scaleEffect(0.7).padding(.trailing, 8)
            } else {
                Waveform(state: model.state, level: model.level, bars: 4).padding(.trailing, 8)
            }
        }
        .contentShape(Rectangle())
    }
}

// MARK: - Expanded panel

struct ExpandedView: View {
    @ObservedObject var model: OnyxModel
    @FocusState private var focused: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Header(model: model)
            Divider().overlay(Color.white.opacity(0.08))
            Conversation(model: model)
            if let c = model.confirm {
                ConfirmCard(request: c, model: model)
                    .transition(.move(edge: .bottom).combined(with: .opacity))
            }
            InputBar(model: model, focused: $focused)
        }
        .foregroundStyle(.white)
        .animation(.easeOut(duration: 0.2), value: model.confirm?.id)
        .onAppear { if model.wantsFocus { DispatchQueue.main.asyncAfter(deadline: .now() + 0.15) { focused = true } } }
    }
}

struct Header: View {
    @ObservedObject var model: OnyxModel

    var body: some View {
        HStack(spacing: 10) {
            Orb(state: model.state, level: model.level, size: 24)
            VStack(alignment: .leading, spacing: 1) {
                Text("ONYX").font(.system(size: 13, weight: .heavy, design: .rounded)).tracking(3)
                Text(model.stateLabel).font(.system(size: 11)).foregroundStyle(.white.opacity(0.55))
            }
            Spacer()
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
            IconButton(symbol: "arrow.uturn.backward", help: "Undo ONYX's last change") { model.undo() }
            IconButton(symbol: "xmark", help: "Close (Esc)") { model.collapse() }
        }
    }
}

struct IconToggle: View {
    var symbolOn: String, symbolOff: String, on: Bool, help: String
    var action: () -> Void
    var body: some View {
        Button(action: action) {
            Image(systemName: on ? symbolOn : symbolOff)
                .font(.system(size: 14, weight: .medium))
                .foregroundStyle(on ? Color(red: 0.35, green: 0.85, blue: 1) : .white.opacity(0.35))
                .frame(width: 24, height: 24)
        }
        .buttonStyle(.plain)
        .help(help)
    }
}

struct IconButton: View {
    var symbol: String, help: String
    var action: () -> Void
    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(.white.opacity(0.55))
                .frame(width: 24, height: 24)
                .background(Circle().fill(Color.white.opacity(0.07)))
        }
        .buttonStyle(.plain)
        .help(help)
    }
}

struct Conversation: View {
    @ObservedObject var model: OnyxModel
    private let suggestions = ["What's on my screen?", "What's on my calendar today?", "Set a 10 minute timer", "Summarize this page"]

    var body: some View {
        ScrollViewReader { proxy in
            ScrollView(.vertical, showsIndicators: false) {
                VStack(alignment: .leading, spacing: 10) {
                    if !model.ready {
                        Label(model.errorText.isEmpty ? "\(model.stateLabel)…" : model.errorText,
                              systemImage: model.errorText.isEmpty ? "hourglass" : "exclamationmark.triangle.fill")
                            .font(.system(size: 13)).foregroundStyle(.white.opacity(0.7))
                    } else if model.request.isEmpty && model.state != "listening" {
                        Text("Say “Onyx…”, type below, or try:")
                            .font(.system(size: 13)).foregroundStyle(.white.opacity(0.5))
                        FlowRow(items: suggestions) { s in
                            Button { model.ask(s) } label: {
                                Text(s).font(.system(size: 12)).padding(.horizontal, 10).padding(.vertical, 5)
                                    .background(Capsule().fill(Color.white.opacity(0.08)))
                            }.buttonStyle(.plain)
                        }
                    }
                    if model.state == "listening" && model.request.isEmpty {
                        HStack(spacing: 10) {
                            Waveform(state: "listening", level: model.level, bars: 9)
                            Text("Listening…").font(.system(size: 13)).foregroundStyle(.white.opacity(0.6))
                        }
                    }
                    if !model.request.isEmpty {
                        HStack(alignment: .top, spacing: 8) {
                            Image(systemName: model.source == "voice" ? "mic.fill" : "keyboard")
                                .font(.system(size: 11)).foregroundStyle(.white.opacity(0.4)).padding(.top, 2)
                            Text(model.request).font(.system(size: 13, weight: .medium)).foregroundStyle(.white.opacity(0.75))
                        }
                    }
                    if !model.tools.isEmpty {
                        FlowRow(items: model.tools) { ToolChipView(chip: $0) }
                    }
                    if !model.answer.isEmpty {
                        Text(model.answer)
                            .font(.system(size: 15))
                            .lineSpacing(2)
                            .textSelection(.enabled)
                            .frame(maxWidth: .infinity, alignment: .leading)
                    } else if model.state == "thinking" {
                        ThinkingDots()
                    }
                    if !model.errorText.isEmpty && model.ready {
                        Label(model.errorText, systemImage: "exclamationmark.triangle.fill")
                            .font(.system(size: 12)).foregroundStyle(.orange)
                    }
                    Color.clear.frame(height: 1).id("end")
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .onChange(of: model.answer) { _ in proxy.scrollTo("end", anchor: .bottom) }
            .onChange(of: model.tools.count) { _ in proxy.scrollTo("end", anchor: .bottom) }
        }
        .frame(maxHeight: .infinity, alignment: .top)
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

struct ConfirmCard: View {
    var request: ConfirmRequest
    @ObservedObject var model: OnyxModel

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            Image(systemName: "hand.raised.fill").font(.system(size: 18)).foregroundStyle(.yellow)
            VStack(alignment: .leading, spacing: 2) {
                Text("Allow ONYX to \(request.what)?").font(.system(size: 13, weight: .semibold)).lineLimit(3)
                Text("Asking because \(request.why).").font(.system(size: 11)).foregroundStyle(.white.opacity(0.5)).lineLimit(2)
            }
            Spacer(minLength: 8)
            Button("Deny") { model.reply(false) }
                .buttonStyle(.plain).font(.system(size: 12, weight: .semibold))
                .padding(.horizontal, 12).padding(.vertical, 6)
                .background(Capsule().fill(Color.white.opacity(0.12)))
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
            Image(systemName: "sparkle").font(.system(size: 12)).foregroundStyle(.white.opacity(0.4))
            TextField("Ask ONYX anything…", text: $model.input)
                .textFieldStyle(.plain)
                .font(.system(size: 14))
                .focused(focused)
                .onSubmit { model.submit() }
                .disabled(!model.ready)
            if model.state == "speaking" {
                IconButton(symbol: "stop.fill", help: "Stop talking") { model.stopSpeaking() }
            }
            Button { model.listen() } label: {
                Image(systemName: model.state == "listening" ? "waveform" : "mic.fill")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundStyle(model.state == "listening" ? .black : .white)
                    .frame(width: 30, height: 30)
                    .background(Circle().fill(model.state == "listening" ? Color(red: 0.35, green: 0.85, blue: 1) : Color.white.opacity(0.12)))
            }
            .buttonStyle(.plain)
            .disabled(!model.ready)
            .help("Talk to ONYX")
        }
        .padding(.horizontal, 12).padding(.vertical, 6)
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
