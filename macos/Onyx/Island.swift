import SwiftUI

// MARK: - The compact island
//
// The notch grows only as much as the moment needs: wings beside the camera for a timer,
// a caption row underneath while you talk, a result card when something is done.
// One black shape springs between these sizes; the content inside cross-fades with a blur.

struct CompactIsland: View {
    @ObservedObject var model: OnyxModel

    private var nh: CGFloat { model.notchSize.height }

    var body: some View {
        // Wing-only pills (music, timer) are narrow, so their wings are too.
        let slim = model.island == .music || model.island == .timer
        let wing: CGFloat = model.island == .music ? 36 : (model.island == .timer ? 50 : 64)
        VStack(spacing: 0) {
            HStack(spacing: 0) {
                leftWing.frame(width: wing, height: nh, alignment: .leading)
                Spacer(minLength: model.notchSize.width - 8)  // the camera housing
                rightWing.frame(width: wing, height: nh, alignment: .trailing)
            }
            .padding(.horizontal, OnyxModel.ear + (slim ? 8 : 12))
            bottom
                .padding(.horizontal, OnyxModel.ear + 18)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: model.island == .result || model.island == .confirm ? .topLeading : .leading)
        }
        .foregroundStyle(.white)
        .contentShape(Rectangle())
    }

    // MARK: wings

    @ViewBuilder private var leftWing: some View {
        switch model.island {
        case .music:
            Artwork(image: model.artwork, size: 21, tint: model.artTint)
                .transition(.scale(scale: 0.6).combined(with: .opacity))
        case .musicCard:
            Image(systemName: model.track?.app == "Spotify" ? "music.note" : "music.note")
                .font(.system(size: 12, weight: .bold)).foregroundStyle(model.artTint)
        case .timer:
            Image(systemName: "timer").font(.system(size: 13, weight: .bold)).foregroundStyle(.orange)
                .symbolEffect(.pulse, options: .repeating)
        case .dictating:
            Image(systemName: "text.cursor").font(.system(size: 13, weight: .bold)).foregroundStyle(Color.mint)
                .symbolEffect(.pulse, options: .repeating)
        case .result where model.resultIcon.isEmpty:
            // Done: the face itself smiles (or looks sad if it failed).
            Eyes(gaze: model.gaze, meter: model.meter, state: "idle", height: 11)
        case .result:
            Image(systemName: resultSymbol).font(.system(size: 15, weight: .semibold))
                .foregroundStyle(model.resultOK ? Color(red: 0.35, green: 0.95, blue: 0.6) : .orange)
                .symbolEffect(.bounce, value: model.successTick)
                .transition(.scale.combined(with: .opacity))
        case .confirm where !(model.confirm?.composer.isEmpty ?? true):
            Eyes(gaze: model.gaze, meter: model.meter, state: "idle", height: 11)
        case .confirm:
            Image(systemName: "hand.raised.fill").font(.system(size: 13, weight: .semibold)).foregroundStyle(.yellow)
        case .alarm:
            Image(systemName: "alarm.fill").font(.system(size: 14, weight: .bold)).foregroundStyle(.orange)
                .symbolEffect(.pulse, options: .repeating)
        default:
            Eyes(gaze: model.gaze, meter: model.meter, state: orbState, height: 11)
        }
    }

    @ViewBuilder private var rightWing: some View {
        switch model.island {
        case .music, .musicCard:
            MusicBars(color: model.artTint, playing: model.track?.playing ?? false)
        case .timer:
            if let t = model.timers.first {
                TimerText(ends: t.ends).font(.system(size: 13, weight: .semibold, design: .rounded)).foregroundStyle(.orange)
            }
        case .listening, .dictating:
            LiveWaveform(meter: model.meter, speaking: false, bars: 5)
        case .working, .thinking:
            if model.state == "speaking" && model.audio.running {
                LiveWaveform(meter: model.meter, speaking: true, bars: 5)
            } else {
                ArcSpinner(color: model.island == .thinking ? Color(red: 0.6, green: 0.5, blue: 1) : Color(red: 0.35, green: 0.85, blue: 1))
                    .frame(width: 14, height: 14)
            }
        case .result:
            if model.state == "speaking" && model.audio.running {
                LiveWaveform(meter: model.meter, speaking: true, bars: 5)
            } else if !model.resultBadge.isEmpty {
                Text(model.resultBadge).font(.system(size: 10.5, weight: .semibold, design: .rounded))
                    .foregroundStyle(.white.opacity(0.45)).lineLimit(1).fixedSize()
            }
        default:
            EmptyView()
        }
    }

    // MARK: the row under the notch

    @ViewBuilder private var bottom: some View {
        switch model.island {
        case .listening:
            Caption(stable: model.captionStable, fresh: model.captionFresh,
                    placeholder: model.pttMode == "command" ? "Listening… let go to send" : "Listening…")
                .transition(.blurReplace)
        case .dictating:
            Caption(stable: model.captionStable, fresh: model.captionFresh,
                    placeholder: model.pttMode == nil ? "Typing…" : "Dictating… let go to type it")
                .transition(.blurReplace)
        case .working, .thinking:
            HStack(spacing: 8) {
                if let path = OnyxModel.appPath(for: model.activeTool) {
                    AppIcon(path: path, size: 18)
                        .transition(.scale(scale: 0.5).combined(with: .opacity))
                } else if model.activeTool.hasPrefix("gmail") || model.activeTool == "compose_gmail_in_brave" {
                    GmailBadge(size: 18).transition(.scale(scale: 0.5).combined(with: .opacity))
                }
                Text(model.status.isEmpty ? (model.island == .thinking ? "Thinking…" : "Working…") : model.status)
                    .font(.system(size: 13.5, weight: .medium))
                    .lineLimit(1).truncationMode(.tail)
                    .foregroundStyle(.white.opacity(0.62))
                    .shimmer()
                    .id(model.status)
                    .transition(.asymmetric(insertion: .move(edge: .bottom).combined(with: .opacity), removal: .opacity))
            }
            .animation(.spring(response: 0.35, dampingFraction: 0.85), value: model.status)
            .transition(.blurReplace)
        case .result:
            Text(model.resultText)
                .font(.system(size: 13.5, weight: .medium))
                .lineSpacing(1)
                .lineLimit(4).truncationMode(.tail)
                .foregroundStyle(.white.opacity(0.95))
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.top, 8)
                .transition(.blurReplace)
        case .confirm:
            if let c = model.confirm {
                if c.composer.isEmpty {
                    CompactConfirm(request: c, model: model).padding(.top, 6).transition(.blurReplace)
                } else {
                    ComposerCard(request: c, model: model).id(c.id).padding(.top, 8).transition(.blurReplace)
                }
            }
        case .musicCard:
            MusicCard(model: model).padding(.top, 2).transition(.blurReplace)
        case .alarm:
            if let r = model.ringing {
                AlarmCard(label: r.label, at: r.at, model: model).padding(.top, 4).transition(.blurReplace)
            }
        default:
            EmptyView()
        }
    }

    private var orbState: String {
        switch model.island {
        case .listening: return "listening"
        case .working, .thinking: return model.state == "speaking" ? "speaking" : "thinking"
        default: return model.state
        }
    }

    private var resultSymbol: String {
        if !model.resultIcon.isEmpty { return model.resultIcon }
        return model.resultOK ? "checkmark.circle.fill" : "exclamationmark.circle.fill"
    }
}

/// Live caption: settled words in white, the newest ones lighter until they settle.
/// Long sentences keep their end in view, like a ticker.
struct Caption: View {
    var stable: String
    var fresh: String
    var placeholder: String

    var body: some View {
        Group {
            if stable.isEmpty && fresh.isEmpty {
                Text(placeholder).foregroundStyle(.white.opacity(0.5)).shimmer()
            } else {
                (Text(stable).foregroundColor(.white) + Text(fresh).foregroundColor(.white.opacity(0.42)))
                    .contentTransition(.opacity)
            }
        }
        .font(.system(size: 13.5, weight: .medium))
        .lineLimit(1)
        .truncationMode(.head)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct CompactConfirm: View {
    var request: ConfirmRequest
    @ObservedObject var model: OnyxModel

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Text("Allow ONYX to \(request.what)?")
                .font(.system(size: 13.5, weight: .semibold)).lineLimit(2)
            HStack(spacing: 8) {
                Text("Or just say yes or no").font(.system(size: 11)).foregroundStyle(.white.opacity(0.45))
                Spacer()
                Button("Deny") { model.reply(false) }
                    .buttonStyle(PillButton(fill: .white.opacity(0.13), text: .white))
                Button("Allow") { model.reply(true) }
                    .buttonStyle(PillButton(fill: .yellow, text: .black))
            }
        }
    }
}

struct PillButton: ButtonStyle {
    var fill: Color
    var text: Color
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 12, weight: .bold))
            .foregroundStyle(text)
            .padding(.horizontal, 14).padding(.vertical, 5)
            .background(Capsule().fill(fill))
            .scaleEffect(configuration.isPressed ? 0.94 : 1)
            .animation(.spring(response: 0.2, dampingFraction: 0.6), value: configuration.isPressed)
    }
}

/// "9:58", counting down once a second with rolling digits.
struct TimerText: View {
    var ends: Date
    var body: some View {
        TimelineView(.periodic(from: .now, by: 1)) { tl in
            let left = max(0, Int(ends.timeIntervalSince(tl.date).rounded(.up)))
            Text(left >= 3600 ? String(format: "%d:%02d:%02d", left / 3600, left / 60 % 60, left % 60)
                              : String(format: "%d:%02d", left / 60, left % 60))
                .monospacedDigit()
                .contentTransition(.numericText(countsDown: true))
                .animation(.snappy, value: left)
        }
    }
}

/// A small arc that spins: lighter than a system spinner and matches the island.
struct ArcSpinner: View {
    var color: Color
    var body: some View {
        TimelineView(.animation) { tl in
            let t = tl.date.timeIntervalSinceReferenceDate
            Circle()
                .trim(from: 0.08, to: 0.08 + 0.55 + 0.2 * sin(t * 2.4))
                .stroke(AngularGradient(colors: [color.opacity(0), color], center: .center),
                        style: StrokeStyle(lineWidth: 2.2, lineCap: .round))
                .rotationEffect(.degrees(t * 360 * 1.1))
        }
    }
}

// MARK: - Light effects

/// A glint that sweeps across text while ONYX works.
struct Shimmer: ViewModifier {
    func body(content: Content) -> some View {
        content.overlay {
            TimelineView(.animation) { tl in
                let t = tl.date.timeIntervalSinceReferenceDate
                let x = CGFloat((t * 0.75).truncatingRemainder(dividingBy: 1.7)) - 0.35
                GeometryReader { g in
                    LinearGradient(colors: [.clear, .white.opacity(0.85), .clear], startPoint: .leading, endPoint: .trailing)
                        .frame(width: max(40, g.size.width * 0.3))
                        .offset(x: g.size.width * x - max(40, g.size.width * 0.3) / 2)
                }
            }
            .mask(content)
            .allowsHitTesting(false)
        }
    }
}

extension View {
    func shimmer() -> some View { modifier(Shimmer()) }
}

/// A soft rotating glow around the island while the model thinks.
struct EdgeGlow: View {
    var top: CGFloat
    var bottom: CGFloat
    var colors: [Color]
    var active: Bool

    var body: some View {
        TimelineView(.animation(minimumInterval: nil, paused: !active)) { tl in
            let angle = (tl.date.timeIntervalSinceReferenceDate * 110).truncatingRemainder(dividingBy: 360)
            let gradient = AngularGradient(colors: colors + [colors[0]], center: .center, angle: .degrees(angle))
            ZStack {
                NotchShape(topRadius: top, bottomRadius: bottom, open: true)
                    .stroke(gradient, lineWidth: 3.5).blur(radius: 8)
                NotchShape(topRadius: top, bottomRadius: bottom, open: true)
                    .stroke(gradient, lineWidth: 1.1)
            }
        }
        .opacity(active ? 1 : 0)
        .animation(.easeInOut(duration: 0.45), value: active)
        .allowsHitTesting(false)
    }
}

/// When something is done, a bright comet runs once around the island's edge.
struct TraceRing: View {
    var tick: Int
    var top: CGFloat
    var bottom: CGFloat
    var color: Color
    private let progress = State(initialValue: CGFloat(0))
    private let opacity = State(initialValue: 0.0)

    var body: some View {
        let p = progress.wrappedValue
        NotchShape(topRadius: top, bottomRadius: bottom, open: true)
            .trim(from: max(0, p - 0.4), to: min(1, p))
            .stroke(LinearGradient(colors: [color.opacity(0), color, .white], startPoint: .leading, endPoint: .trailing),
                    style: StrokeStyle(lineWidth: 2.2, lineCap: .round))
            .shadow(color: color.opacity(0.9), radius: 6)
            .opacity(opacity.wrappedValue)
            .allowsHitTesting(false)
            .onChange(of: tick) {
                progress.wrappedValue = 0
                opacity.wrappedValue = 1
                withAnimation(.easeInOut(duration: 0.85)) { progress.wrappedValue = 1.4 }
                withAnimation(.easeOut(duration: 0.45).delay(0.75)) { opacity.wrappedValue = 0 }
            }
    }
}

/// An alarm going off: big time, Snooze and Stop.
struct AlarmCard: View {
    var label: String
    var at: String
    @ObservedObject var model: OnyxModel
    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            VStack(alignment: .leading, spacing: 1) {
                Text(at).font(.system(size: 26, weight: .bold, design: .rounded)).monospacedDigit()
                Text(label == "Alarm" ? "Alarm" : label).font(.system(size: 12, weight: .medium)).foregroundStyle(.white.opacity(0.6))
            }
            Spacer()
            Button("Snooze") { model.alarm(snooze: true) }
                .buttonStyle(PillButton(fill: .white.opacity(0.14), text: .white))
            Button("Stop") { model.alarm(snooze: false) }
                .buttonStyle(PillButton(fill: .orange, text: .black))
        }
    }
}


// MARK: - App icons

/// A real app's icon (Music, Maps, Messages…), so you can see which app ONYX is working in.
struct AppIcon: View {
    var path: String
    var size: CGFloat
    var body: some View {
        Image(nsImage: NSWorkspace.shared.icon(forFile: path))
            .resizable().interpolation(.high)
            .frame(width: size, height: size)
    }
}

/// Gmail has no Mac app; a small red envelope stands in for it.
struct GmailBadge: View {
    var size: CGFloat
    var body: some View {
        RoundedRectangle(cornerRadius: size * 0.26, style: .continuous)
            .fill(LinearGradient(colors: [Color(red: 0.92, green: 0.26, blue: 0.21), Color(red: 0.78, green: 0.13, blue: 0.12)],
                                 startPoint: .top, endPoint: .bottom))
            .frame(width: size, height: size)
            .overlay(Image(systemName: "envelope.fill").font(.system(size: size * 0.52, weight: .bold)).foregroundStyle(.white))
    }
}

// MARK: - Composer

/// Before ONYX sends an email or a message, it shows the draft here: every field is editable,
/// and nothing leaves the Mac until you press Send (or say "send it").
struct ComposerCard: View {
    var request: ConfirmRequest
    @ObservedObject var model: OnyxModel
    private let to: State<String>
    private let subject: State<String>
    private let bodyText: State<String>

    init(request: ConfirmRequest, model: OnyxModel) {
        self.request = request
        self.model = model
        to = State(initialValue: request.args["to"] ?? "")
        subject = State(initialValue: request.args["subject"] ?? "")
        bodyText = State(initialValue: request.args["body"] ?? request.args["text"] ?? "")
    }

    private var isMail: Bool { request.composer == "mail" }
    private var isReply: Bool { request.args["message_id"] != nil }
    private var title: String {
        switch request.composer {
        case "mail": return isReply ? "Reply" : "New Message"
        default: return "WhatsApp"
        }
    }
    private var accent: Color {
        request.composer == "whatsapp" ? Color(red: 0.15, green: 0.82, blue: 0.4)
            : request.composer == "mail" ? Color(red: 0.26, green: 0.52, blue: 1) : Color(red: 0.2, green: 0.6, blue: 1)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack(spacing: 8) {
                icon
                Text(title).font(.system(size: 13.5, weight: .bold))
                Spacer()
                Button { model.reply(false) } label: {
                    Image(systemName: "xmark").font(.system(size: 10, weight: .bold))
                        .frame(width: 22, height: 22).background(Circle().fill(.white.opacity(0.12)))
                }
                .buttonStyle(PillPress()).help("Cancel").accessibilityLabel("Cancel")
            }
            if !isReply {
                HStack(spacing: 6) {
                    Text("To").font(.system(size: 12, weight: .medium)).foregroundStyle(.white.opacity(0.45))
                    TextField("Recipient", text: to.projectedValue)
                        .textFieldStyle(.plain).font(.system(size: 12.5, weight: .medium))
                        .padding(.horizontal, 9).padding(.vertical, 3)
                        .background(Capsule().fill(accent.opacity(0.22)))
                        .fixedSize(horizontal: true, vertical: false)
                        .accessibilityLabel(isMail ? "Email recipients" : "Recipient")
                    Spacer(minLength: 0)
                }
            }
            if isMail && !isReply {
                field {
                    TextField("Subject", text: subject.projectedValue)
                        .textFieldStyle(.plain).font(.system(size: 12.5, weight: .semibold))
                        .accessibilityLabel("Email subject")
                }
            }
            field {
                TextField(isMail ? "Message" : "Text", text: bodyText.projectedValue, axis: .vertical)
                    .textFieldStyle(.plain).font(.system(size: 12.5))
                    .lineLimit(isMail ? 4...7 : 2...4)
                    .accessibilityLabel(isMail ? "Email body" : "Message text")
            }
            HStack(spacing: 8) {
                Text("Or say “send it”").font(.system(size: 11)).foregroundStyle(.white.opacity(0.4))
                Button {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(bodyText.wrappedValue, forType: .string)
                } label: { Image(systemName: "doc.on.doc").font(.system(size: 11, weight: .semibold)) }
                    .buttonStyle(PillPress()).foregroundStyle(.white.opacity(0.5)).help("Copy the text")
                Spacer()
                Button { send() } label: {
                    HStack(spacing: 5) {
                        Text("Send")
                        Image(systemName: "paperplane.fill").font(.system(size: 10.5, weight: .bold))
                    }
                }
                .buttonStyle(PillButton(fill: accent, text: .white))
                .keyboardShortcut(.return, modifiers: .command)
                .disabled(to.wrappedValue.trimmingCharacters(in: .whitespaces).isEmpty && !isReply)
                .accessibilityLabel("Send")
            }
        }
        .foregroundStyle(.white)
    }

    @ViewBuilder private var icon: some View {
        if isMail {
            GmailBadge(size: 20)
        } else if let path = OnyxModel.appPath(for: request.tool) {
            AppIcon(path: path, size: 20)
        } else {
            Image(systemName: "message.fill").foregroundStyle(accent)
        }
    }

    private func field<C: View>(@ViewBuilder _ content: () -> C) -> some View {
        content()
            .padding(.horizontal, 10).padding(.vertical, 6)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(RoundedRectangle(cornerRadius: 9, style: .continuous).fill(.white.opacity(0.07)))
            .overlay(RoundedRectangle(cornerRadius: 9, style: .continuous).stroke(.white.opacity(0.08), lineWidth: 0.7))
    }

    private func send() {
        var edits = request.args
        if edits["to"] != nil { edits["to"] = to.wrappedValue.trimmingCharacters(in: .whitespaces) }
        if edits["subject"] != nil { edits["subject"] = subject.wrappedValue }
        if edits["body"] != nil { edits["body"] = bodyText.wrappedValue }
        if edits["text"] != nil { edits["text"] = bodyText.wrappedValue }
        model.reply(true, edits: edits)
    }
}
