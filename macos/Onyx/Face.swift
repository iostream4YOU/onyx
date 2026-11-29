import AppKit
import SwiftUI

// MARK: - Fast-changing values, kept out of the main model
//
// The mic level and frequency bands change ~30 times a second, and the gaze with every mouse
// move. If they lived on OnyxModel, every change would re-evaluate every view observing the
// model (the whole panel and conversation). Here only the few views that draw them update.

final class Meter: ObservableObject {
    @Published var level: Double = 0                                // your voice, 0...1
    @Published var mic = [Double](repeating: 0, count: 9)           // your voice, by frequency band
    @Published var out = [Double](repeating: 0, count: 9)           // ONYX's voice, by frequency band
}

/// ONYX's face: a single glowing iris that watches the cursor, blinks, and reacts.
final class Gaze: ObservableObject {
    enum Mood: Equatable { case neutral, happy, love, sad, surprised, sleepy }

    @Published var look = CGVector.zero    // where it's looking, each axis -1...1 (y down)
    @Published var lid: CGFloat = 0        // 0 open, 1 closed
    @Published var mood: Mood = .neutral
    @Published var hearts = 0              // bumps -> a little burst of hearts

    private var lastMove = Date()
    private var moodWork: DispatchWorkItem?
    private var taps: [Date] = []

    init() {
        scheduleBlink()
        Timer.scheduledTimer(withTimeInterval: 10, repeats: true) { [weak self] _ in self?.checkSleepy() }
    }

    /// Look from `eye` (screen point) towards `point`; far away it looks fully that way, close by only a little.
    func lookAt(_ point: NSPoint, from eye: NSPoint) {
        let dx = point.x - eye.x, dy = point.y - eye.y
        let d = max(1, hypot(dx, dy))
        let k = min(1, d / 420)
        let v = CGVector(dx: dx / d * k, dy: -dy / d * k)  // screen y goes up, view y goes down
        lastMove = Date()
        if mood == .sleepy { setMood(.neutral); blink() }
        guard abs(v.dx - look.dx) > 0.015 || abs(v.dy - look.dy) > 0.015 else { return }
        withAnimation(.interactiveSpring(response: 0.22, dampingFraction: 0.72)) { look = v }
    }

    func blink() {
        withAnimation(.easeIn(duration: 0.07)) { lid = 1 }
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.09) { [weak self] in
            withAnimation(.easeOut(duration: 0.11)) { self?.lid = self?.mood == .sleepy ? 0.55 : 0 }
        }
    }

    private func scheduleBlink() {
        let next = Double.random(in: 2.6...6.2)
        DispatchQueue.main.asyncAfter(deadline: .now() + next) { [weak self] in
            guard let self else { return }
            if self.mood == .neutral || self.mood == .sleepy {
                self.blink()
                if Double.random(in: 0...1) < 0.18 {  // now and then, a double blink
                    DispatchQueue.main.asyncAfter(deadline: .now() + 0.26) { [weak self] in self?.blink() }
                }
            }
            self.scheduleBlink()
        }
    }

    /// Show a feeling for a moment, then go back to neutral.
    func react(_ m: Mood, for seconds: Double) {
        setMood(m)
        moodWork?.cancel()
        let w = DispatchWorkItem { [weak self] in self?.setMood(.neutral) }
        moodWork = w
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds, execute: w)
    }

    private func setMood(_ m: Mood) {
        withAnimation(.spring(response: 0.32, dampingFraction: 0.6)) {
            mood = m
            lid = m == .sleepy ? 0.55 : 0
        }
    }

    /// A tap makes it smile; a few quick taps and it's smitten.
    func tapped() {
        let now = Date()
        taps = taps.filter { now.timeIntervalSince($0) < 1.4 } + [now]
        if taps.count >= 3 {
            taps.removeAll()
            react(.love, for: 2.2)
            hearts += 1
        } else if mood != .love {
            react(.happy, for: 1.3)
        }
    }

    private func checkSleepy() {
        if mood == .neutral && Date().timeIntervalSince(lastMove) > 120 { setMood(.sleepy) }
    }
}

// MARK: - The eyes

/// ONYX's face: two rounded eyes that look at the cursor, blink and emote.
struct Eyes: View {
    @ObservedObject var gaze: Gaze
    @ObservedObject var meter: Meter
    var state: String
    var height: CGFloat  // height of one eye

    var body: some View {
        let h = height, w = height * 0.56, gap = height * 0.62
        let busy = state == "thinking" || state == "transcribing" || state == "working" || state == "reading"
        let voice = state == "speaking" ? (meter.out.max() ?? 0) : (state == "listening" || state == "dictating" ? meter.level : 0)
        TimelineView(.animation(minimumInterval: 1 / 30, paused: !busy && gaze.mood != .sleepy)) { tl in
            let t = tl.date.timeIntervalSinceReferenceDate
            // Thinking: glance up, drifting side to side. Sad: look down. Otherwise: the cursor.
            let look: CGVector = busy ? CGVector(dx: 0.55 * sin(t * 1.3), dy: -0.7)
                : gaze.mood == .sad ? CGVector(dx: 0, dy: 0.75) : gaze.look
            let bob: CGFloat = gaze.mood == .sleepy ? CGFloat(sin(t * 1.6)) * h * 0.06 : 0
            HStack(spacing: gap) {
                eye(left: true, w: w, h: h, look: look, voice: voice)
                eye(left: false, w: w, h: h, look: look, voice: voice)
            }
            // Vertical travel is kept small so, under the notch, the eyes never rise into the camera housing.
            .offset(x: look.dx * h * 0.42, y: look.dy * h * 0.15 + bob)
        }
        .frame(width: 2 * w + gap + h * 0.9, height: h * 1.5)
        .drawingGroup()
    }

    @ViewBuilder
    private func eye(left: Bool, w: CGFloat, h: CGFloat, look: CGVector, voice: Double) -> some View {
        let color = Self.color(state: state, mood: gaze.mood)
        switch gaze.mood {
        case .happy:
            SmileArc().stroke(color, style: StrokeStyle(lineWidth: w * 0.62, lineCap: .round))
                .frame(width: w * 1.35, height: h * 0.34)
                .shadow(color: color.opacity(0.6), radius: 3)
                .transition(.scale(scale: 0.5).combined(with: .opacity))
        case .love:
            HeartShape().fill(Color(red: 1, green: 0.36, blue: 0.56))
                .frame(width: w * 1.9, height: w * 1.75)
                .shadow(color: .pink.opacity(0.8), radius: 4)
                .phaseAnimator([1.0, 1.18]) { v, k in v.scaleEffect(k) } animation: { _ in .easeInOut(duration: 0.3) }
                .transition(.scale(scale: 0.3).combined(with: .opacity))
        default:
            // Looking sideways, the far eye narrows a little: a hint of a turning head.
            let turn = look.dx * (left ? -1 : 1)
            let widen: CGFloat = gaze.mood == .surprised ? 1.16 : 1 + CGFloat(voice) * 0.16
            let lid = min(1, max(gaze.lid, gaze.mood == .sad ? 0.38 : 0))
            RoundedRectangle(cornerRadius: w / 2, style: .continuous)
                .fill(color)
                .frame(width: w * (1 + 0.12 * turn), height: h)
                .scaleEffect(widen)
                .scaleEffect(x: 1, y: max(0.1, 1 - lid), anchor: gaze.mood == .sad ? .bottom : .center)
                .rotationEffect(.degrees(gaze.mood == .sad ? (left ? -14 : 14) : 0))
                .shadow(color: color.opacity(0.55), radius: 3)
                .transition(.scale(scale: 0.6).combined(with: .opacity))
        }
    }

    /// White at rest; a hint of colour says what ONYX is doing.
    static func color(state: String, mood: Gaze.Mood) -> Color {
        if mood == .love { return Color(red: 1, green: 0.36, blue: 0.56) }
        switch state {
        case "listening", "dictating": return Color(red: 0.55, green: 0.92, blue: 1)
        case "thinking", "reading", "transcribing", "working": return Color(red: 0.78, green: 0.72, blue: 1)
        case "error": return Color(red: 1, green: 0.62, blue: 0.4)
        default: return .white
        }
    }
}

/// A closed, smiling eye: ◠
struct SmileArc: Shape {
    func path(in r: CGRect) -> Path {
        var p = Path()
        p.move(to: CGPoint(x: r.minX, y: r.maxY))
        p.addQuadCurve(to: CGPoint(x: r.maxX, y: r.maxY), control: CGPoint(x: r.midX, y: r.minY - r.height * 0.9))
        return p
    }
}

struct HeartShape: Shape {
    func path(in r: CGRect) -> Path {
        let w = r.width, h = r.height
        var p = Path()
        p.move(to: CGPoint(x: r.midX, y: r.maxY))
        p.addCurve(to: CGPoint(x: r.minX, y: r.minY + h * 0.32), control1: CGPoint(x: r.midX - w * 0.1, y: r.maxY - h * 0.2),
                   control2: CGPoint(x: r.minX, y: r.minY + h * 0.62))
        p.addArc(center: CGPoint(x: r.minX + w * 0.25, y: r.minY + h * 0.28), radius: w * 0.25, startAngle: .degrees(170), endAngle: .degrees(-10), clockwise: false)
        p.addArc(center: CGPoint(x: r.maxX - w * 0.25, y: r.minY + h * 0.28), radius: w * 0.25, startAngle: .degrees(190), endAngle: .degrees(10), clockwise: false)
        p.addCurve(to: CGPoint(x: r.midX, y: r.maxY), control1: CGPoint(x: r.maxX, y: r.minY + h * 0.62),
                   control2: CGPoint(x: r.midX + w * 0.1, y: r.maxY - h * 0.2))
        return p
    }
}

/// Little hearts that float away from the iris when it's tapped a few times.
struct HeartBurst: View {
    var trigger: Int
    var body: some View {
        ZStack {
            ForEach(0..<5, id: \.self) { i in
                let angle = Double(i) / 5 * 140 + 20  // fan out below and to the sides
                let dx = CGFloat(cos(angle * .pi / 180)) * 46, dy = CGFloat(sin(angle * .pi / 180)) * 40 + 10
                HeartShape().fill(Color(red: 1, green: 0.4 + Double(i) * 0.06, blue: 0.6))
                    .frame(width: 9, height: 8.5)
                    .keyframeAnimator(initialValue: HeartState(), trigger: trigger) { v, st in
                        v.scaleEffect(st.scale).offset(x: st.x, y: st.y).opacity(st.opacity)
                    } keyframes: { _ in
                        KeyframeTrack(\.scale) {
                            SpringKeyframe(1.2, duration: 0.25 + Double(i) * 0.03)
                            CubicKeyframe(0.6, duration: 0.9)
                        }
                        KeyframeTrack(\.x) { CubicKeyframe(dx, duration: 1.1 + Double(i) * 0.05) }
                        KeyframeTrack(\.y) { CubicKeyframe(dy, duration: 1.1 + Double(i) * 0.05) }
                        KeyframeTrack(\.opacity) {
                            LinearKeyframe(1, duration: 0.05)
                            LinearKeyframe(1, duration: 0.6)
                            CubicKeyframe(0, duration: 0.5)
                        }
                    }
            }
        }
        .allowsHitTesting(false)
    }

    struct HeartState {
        var scale: CGFloat = 0.2
        var x: CGFloat = 0
        var y: CGFloat = 0
        var opacity: Double = 0
    }
}

/// The resting notch: ONYX's eyes peek out just under the camera.
/// They sit in the chin below the hardware notch, centred in it, and are masked to it, so no
/// part of them can ever end up hidden behind the camera housing.
struct IdleFace: View {
    @ObservedObject var model: OnyxModel
    var body: some View {
        let peek = model.island == .peek
        VStack(spacing: 0) {
            Color.clear.frame(height: model.notchSize.height)  // the camera housing: never draw here
            Eyes(gaze: model.gaze, meter: model.meter, state: model.state == "error" ? "error" : "idle",
                 height: peek ? 11.5 : 10.5)
                .frame(maxWidth: .infinity)
                .frame(height: OnyxModel.chin + (peek ? 6 : 0))
                .mask(Rectangle())
                .contentShape(Rectangle())
                .onTapGesture { model.gaze.tapped() }
            Spacer(minLength: 0)
        }
    }
}

/// Live views of the fast-changing values (they observe the Meter, not the whole model).
struct LiveWaveform: View {
    @ObservedObject var meter: Meter
    var speaking: Bool
    var bars: Int
    var body: some View {
        Waveform(state: speaking ? "speaking" : "listening", level: meter.level, bars: bars, bands: speaking ? meter.out : meter.mic)
    }
}

/// Hosts the heart burst; observes the face, so a tap count change re-renders just this.
struct GazeHearts: View {
    @ObservedObject var gaze: Gaze
    var body: some View { HeartBurst(trigger: gaze.hearts) }
}
