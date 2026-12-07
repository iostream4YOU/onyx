import SwiftUI

// MARK: - Palette

enum Onyx {
    /// Pure AMOLED black (#000000), the same black as the notch cut-out, so the island reads as part of it.
    static let black = Color(red: 0, green: 0, blue: 0)
    /// Apple Intelligence-style glow colours, saturated enough to read against pure black.
    static let glow: [Color] = [
        Color(red: 0.36, green: 0.52, blue: 1.00),   // blue
        Color(red: 0.69, green: 0.42, blue: 1.00),   // violet
        Color(red: 1.00, green: 0.45, blue: 0.80),   // pink
        Color(red: 1.00, green: 0.38, blue: 0.42),   // coral
        Color(red: 1.00, green: 0.68, blue: 0.30),   // amber
        Color(red: 0.30, green: 0.80, blue: 1.00),   // cyan
    ]
    static let cyan = Color(red: 0.35, green: 0.85, blue: 1)
}

// MARK: - Liquid glass

/// The light that runs along the edge of a piece of glass: bright where light hits the top-left,
/// faint along the sides, a softer catch-light bottom-right.
struct SpecularRim<S: InsettableShape>: View {
    var shape: S
    var strength: Double = 1
    var body: some View {
        shape.strokeBorder(
            LinearGradient(stops: [
                .init(color: .white.opacity(0.42 * strength), location: 0),
                .init(color: .white.opacity(0.10 * strength), location: 0.35),
                .init(color: .white.opacity(0.03 * strength), location: 0.6),
                .init(color: .white.opacity(0.18 * strength), location: 1),
            ], startPoint: .topLeading, endPoint: .bottomTrailing),
            lineWidth: 0.8)
        .allowsHitTesting(false)
    }
}

struct LiquidGlass<S: InsettableShape>: ViewModifier {
    var shape: S
    var tint: Color?
    var interactive: Bool

    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency

    func body(content: Content) -> some View {
        content
            .background { fallback }
            .modifier(SystemGlass(shape: shape, tint: tint, interactive: interactive, enabled: !reduceTransparency))
            .overlay(SpecularRim(shape: shape))
    }

    /// Under macOS 26 (or with Reduce Transparency), a frosted fill that looks close to glass on black.
    @ViewBuilder private var fallback: some View {
        if reduceTransparency || !SystemGlass<S>.available {
            shape.fill(LinearGradient(colors: [.white.opacity(0.13), .white.opacity(0.05)], startPoint: .top, endPoint: .bottom))
                .overlay(shape.fill((tint ?? .clear).opacity(0.18)))
        }
    }
}

/// Apple's Liquid Glass (macOS 26+): refracts and catches light, and reacts to the pointer when interactive.
private struct SystemGlass<S: InsettableShape>: ViewModifier {
    var shape: S
    var tint: Color?
    var interactive: Bool
    var enabled: Bool

    static var available: Bool { if #available(macOS 26.0, *) { return true } else { return false } }

    func body(content: Content) -> some View {
        if #available(macOS 26.0, *), enabled {
            var glass = Glass.regular
            if let tint { glass = glass.tint(tint.opacity(0.35)) }
            if interactive { glass = glass.interactive() }
            return AnyView(content.glassEffect(glass, in: shape))
        }
        return AnyView(content)
    }
}

extension View {
    /// Liquid glass behind this view, in `shape`, with a specular rim.
    func liquidGlass<S: InsettableShape>(_ shape: S, tint: Color? = nil, interactive: Bool = false) -> some View {
        modifier(LiquidGlass(shape: shape, tint: tint, interactive: interactive))
    }

    func liquidGlass(cornerRadius: CGFloat, tint: Color? = nil, interactive: Bool = false) -> some View {
        liquidGlass(RoundedRectangle(cornerRadius: cornerRadius, style: .continuous), tint: tint, interactive: interactive)
    }

    /// A light frosted fill with a glass rim, for things that sit inside a glass card (glass on glass looks muddy).
    func softGlass<S: InsettableShape>(_ shape: S, tint: Color? = nil, strength: Double = 1) -> some View {
        background {
            shape.fill(LinearGradient(colors: [.white.opacity(0.14 * strength), .white.opacity(0.05 * strength)],
                                      startPoint: .top, endPoint: .bottom))
                .overlay(shape.fill((tint ?? .clear).opacity(0.2)))
        }
        .overlay(SpecularRim(shape: shape, strength: 0.75 * strength))
    }

    /// A solid, coloured "jelly" button: the colour with a glossy top highlight and a glass rim.
    func jelly(_ color: Color) -> some View {
        background {
            Capsule().fill(color)
                .overlay(Capsule().fill(LinearGradient(colors: [.white.opacity(0.35), .clear], startPoint: .top, endPoint: .center)))
                .shadow(color: color.opacity(0.45), radius: 6, y: 1)
        }
        .overlay(SpecularRim(shape: Capsule(), strength: 1.2))
    }
}

// MARK: - Siri-style glow

/// The Apple Intelligence glow, traced around the notch: soft layers of colour that flow around the edge,
/// spilling inside the black and haloing outside it, and swelling with your voice.
struct SiriGlow: View {
    var top: CGFloat
    var bottom: CGFloat
    var active: Bool
    @ObservedObject var meter: Meter

    var body: some View {
        TimelineView(.animation(minimumInterval: nil, paused: !active)) { tl in
            let t = tl.date.timeIntervalSinceReferenceDate
            let voice = min(1, meter.level * 2.2)
            let outline = NotchShape(topRadius: top, bottomRadius: bottom, open: true)
            let fill = NotchShape(topRadius: top, bottomRadius: bottom)
            // Every layer shares one angle: layers turning at different speeds average out to a single lavender.
            // Wrapped to 0..<360: raw seconds × speed is ~10^10 degrees, too big for the GPU's float maths.
            let g = gradient((t * 55).truncatingRemainder(dividingBy: 360))
            ZStack {
                // Halo outside the shape.
                outline.stroke(g, lineWidth: 6 + 8 * voice).blur(radius: 14 + 10 * voice).opacity(0.6 + 0.3 * voice)
                // Glow spilling inward from the edge, kept inside the black.
                ZStack {
                    outline.stroke(g, lineWidth: 16 + 14 * voice).blur(radius: 12).opacity(0.75)
                    outline.stroke(g, lineWidth: 5 + 3 * voice).blur(radius: 3)
                    outline.stroke(g, lineWidth: 1.6)
                }
                .mask(fill)
            }
            .animation(.easeOut(duration: 0.12), value: voice)
        }
        .opacity(active ? 1 : 0)
        .animation(.easeInOut(duration: 0.5), value: active)
        .allowsHitTesting(false)
    }

    /// The colour cycle repeated twice, so even the long, flat bottom edge (a narrow slice of angles
    /// seen from the centre) shows the whole spectrum flowing past instead of one blended colour.
    private static let cycle = Array(repeating: Onyx.glow, count: 2).flatMap { $0 } + [Onyx.glow[0]]

    private func gradient(_ angle: Double) -> AngularGradient {
        AngularGradient(colors: Self.cycle, center: .center, angle: .degrees(angle))
    }
}

// MARK: - Buttons

/// Coloured pills (Allow, Stop, Send) are jelly; neutral ones (Deny, Snooze) are glass.
struct PillLook: ViewModifier {
    var fill: Color
    var prominent: Bool
    func body(content: Content) -> some View {
        if prominent { content.jelly(fill) } else { content.liquidGlass(Capsule(), interactive: true) }
    }
}

/// The input bar's round mic/send button: a cyan jelly when it will send or is listening, glass otherwise.
struct SendButtonLook: ViewModifier {
    var prominent: Bool
    func body(content: Content) -> some View {
        if prominent { content.background(Circle().fill(Onyx.cyan)).overlay(SpecularRim(shape: Circle(), strength: 1.2)) }
        else { content.softGlass(Circle()) }
    }
}
