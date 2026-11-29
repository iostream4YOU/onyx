import AppKit
import SwiftUI

struct Track: Equatable {
    var title: String
    var artist: String
    var album: String
    var playing: Bool
    var app: String  // "Music" or "Spotify"
}

/// What's playing in Apple Music or Spotify, for the notch.
///
/// Both apps announce every play, pause and track change as a distributed notification, so ONYX
/// learns about changes instantly without polling. Only the cover art needs AppleScript (macOS asks
/// once whether ONYX may control Music; that's the user's choice to make).
final class NowPlaying {
    private weak var model: OnyxModel?
    private let queue = DispatchQueue(label: "onyx.nowplaying", qos: .userInitiated)
    private var artKey = ""

    init(model: OnyxModel) {
        self.model = model
        let dnc = DistributedNotificationCenter.default()
        dnc.addObserver(forName: Notification.Name("com.apple.Music.playerInfo"), object: nil, queue: .main) { [weak self] n in
            self?.update(n.userInfo, app: "Music")
        }
        dnc.addObserver(forName: Notification.Name("com.spotify.client.PlaybackStateChanged"), object: nil, queue: .main) { [weak self] n in
            self?.update(n.userInfo, app: "Spotify")
        }
        // Something may already be playing when ONYX starts.
        for (bundle, app) in [("com.apple.Music", "Music"), ("com.spotify.client", "Spotify")]
        where !NSRunningApplication.runningApplications(withBundleIdentifier: bundle).isEmpty {
            refresh(app: app)
        }
    }

    private func update(_ info: [AnyHashable: Any]?, app: String) {
        guard let info else { return }
        let state = info["Player State"] as? String ?? ""
        if state == "Stopped" || (info["Name"] as? String ?? "").isEmpty {
            model?.setTrack(nil, artwork: nil)
            return
        }
        let t = Track(title: info["Name"] as? String ?? "", artist: info["Artist"] as? String ?? "",
                      album: info["Album"] as? String ?? "", playing: state == "Playing", app: app)
        model?.setTrack(t, artwork: nil, keepArt: "\(t.app)|\(t.title)|\(t.artist)" == artKey)
        fetchArtwork(for: t)
    }

    /// Ask the app directly (used once at launch).
    func refresh(app: String) {
        queue.async { [weak self] in
            let script = """
            tell application "\(app)"
                if player state is stopped then return ""
                return (name of current track) & "\\n" & (artist of current track) & "\\n" & (album of current track) & "\\n" & (player state as text)
            end tell
            """
            guard let out = Self.run(script)?.stringValue, !out.isEmpty else { return }
            let parts = out.components(separatedBy: "\n")
            guard parts.count >= 4 else { return }
            DispatchQueue.main.async {
                self?.update(["Name": parts[0], "Artist": parts[1], "Album": parts[2],
                              "Player State": parts[3] == "playing" ? "Playing" : "Paused"], app: app)
            }
        }
    }

    private func fetchArtwork(for t: Track) {
        let key = "\(t.app)|\(t.title)|\(t.artist)"
        guard key != artKey else { return }
        artKey = key
        queue.async { [weak self] in
            var image: NSImage?
            if t.app == "Music" {
                let d = Self.run("tell application \"Music\" to if (count of artworks of current track) > 0 then return raw data of artwork 1 of current track")
                if let data = d?.data, !data.isEmpty { image = NSImage(data: data) }
            } else if let s = Self.run("tell application \"Spotify\" to return artwork url of current track")?.stringValue,
                      let url = URL(string: s), let data = try? Data(contentsOf: url) {
                image = NSImage(data: data)
            }
            DispatchQueue.main.async {
                guard let self, self.artKey == key else { return }
                self.model?.setArtwork(image)
            }
        }
    }

    /// play/pause, next, previous
    func command(_ verb: String) {
        guard let app = model?.track?.app else { return }
        let v = ["toggle": "playpause", "next": "next track", "previous": "previous track"][verb] ?? verb
        queue.async { _ = Self.run("tell application \"\(app)\" to \(v)") }
    }

    func openPlayer() {
        guard let app = model?.track?.app else { return }
        let bundle = app == "Spotify" ? "com.spotify.client" : "com.apple.Music"
        if let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: bundle) {
            NSWorkspace.shared.openApplication(at: url, configuration: NSWorkspace.OpenConfiguration())
        }
    }

    private static func run(_ source: String) -> NSAppleEventDescriptor? {
        var err: NSDictionary?
        let result = NSAppleScript(source: source)?.executeAndReturnError(&err)
        if let err { Log.write("nowplaying: \(err[NSAppleScript.errorMessage] ?? err)") }
        return result
    }

    /// The cover's dominant colour, brightened so it reads on black.
    static func tint(of image: NSImage) -> Color {
        guard let cg = image.cgImage(forProposedRect: nil, context: nil, hints: nil) else { return .pink }
        var px = [UInt8](repeating: 0, count: 4 * 6 * 6)
        guard let ctx = CGContext(data: &px, width: 6, height: 6, bitsPerComponent: 8, bytesPerRow: 24,
                                  space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else { return .pink }
        ctx.interpolationQuality = .medium
        ctx.draw(cg, in: CGRect(x: 0, y: 0, width: 6, height: 6))
        // Pick the most colourful of the 36 samples, not the average (averages turn grey).
        var best = (h: CGFloat(0), s: CGFloat(0), b: CGFloat(0), score: CGFloat(-1))
        for i in stride(from: 0, to: px.count, by: 4) {
            let c = NSColor(red: CGFloat(px[i]) / 255, green: CGFloat(px[i + 1]) / 255, blue: CGFloat(px[i + 2]) / 255, alpha: 1)
            var h: CGFloat = 0, s: CGFloat = 0, b: CGFloat = 0, a: CGFloat = 0
            c.getHue(&h, saturation: &s, brightness: &b, alpha: &a)
            let score = s * 0.7 + b * 0.3
            if score > best.score { best = (h, s, b, score) }
        }
        return Color(hue: best.h, saturation: min(1, max(0.45, best.s)), brightness: max(0.85, best.b))
    }
}

/// Four bars that dance while music plays (decorative: macOS doesn't share other apps' audio).
struct MusicBars: View {
    var color: Color
    var playing: Bool
    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 30, paused: !playing)) { tl in
            let t = tl.date.timeIntervalSinceReferenceDate
            HStack(alignment: .center, spacing: 2.2) {
                ForEach(0..<4, id: \.self) { i in
                    let phase = Double(i) * 1.7
                    let h = playing ? 0.35 + 0.65 * abs(sin(t * (3.1 + Double(i) * 0.9) + phase)) : 0.2
                    Capsule().fill(color).frame(width: 2.6, height: 3 + 12 * h)
                }
            }
            .frame(height: 16)
        }
    }
}

struct Artwork: View {
    var image: NSImage?
    var size: CGFloat
    var tint: Color
    var body: some View {
        Group {
            if let image {
                Image(nsImage: image).resizable().aspectRatio(contentMode: .fill)
            } else {
                ZStack {
                    LinearGradient(colors: [tint.opacity(0.9), tint.opacity(0.4)], startPoint: .topLeading, endPoint: .bottomTrailing)
                    Image(systemName: "music.note").font(.system(size: size * 0.45, weight: .bold)).foregroundStyle(.white.opacity(0.9))
                }
            }
        }
        .frame(width: size, height: size)
        .clipShape(RoundedRectangle(cornerRadius: size * 0.22, style: .continuous))
    }
}

/// The card that opens when you hover over the playing music.
struct MusicCard: View {
    @ObservedObject var model: OnyxModel
    var body: some View {
        if let t = model.track {
            HStack(spacing: 12) {
                Artwork(image: model.artwork, size: 50, tint: model.artTint)
                    .shadow(color: model.artTint.opacity(0.5), radius: 8)
                    .onTapGesture { model.nowPlaying?.openPlayer() }
                VStack(alignment: .leading, spacing: 2) {
                    Text(t.title).font(.system(size: 13.5, weight: .semibold)).lineLimit(1)
                    Text(t.artist).font(.system(size: 12)).foregroundStyle(.white.opacity(0.6)).lineLimit(1)
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                HStack(spacing: 4) {
                    MediaButton(symbol: "backward.fill") { model.nowPlaying?.command("previous") }
                    MediaButton(symbol: t.playing ? "pause.fill" : "play.fill", big: true) { model.nowPlaying?.command("toggle") }
                    MediaButton(symbol: "forward.fill") { model.nowPlaying?.command("next") }
                }
            }
            .foregroundStyle(.white)
        }
    }
}

struct MediaButton: View {
    var symbol: String
    var big = false
    var action: () -> Void
    private let hover = State(initialValue: false)
    var body: some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: big ? 17 : 13, weight: .bold))
                .contentTransition(.symbolEffect(.replace))
                .frame(width: big ? 34 : 28, height: big ? 34 : 28)
                .background(Circle().fill(Color.white.opacity(hover.wrappedValue ? 0.14 : 0)))
        }
        .buttonStyle(PillPress())
        .onHover { hover.wrappedValue = $0 }
    }
}

struct PillPress: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.88 : 1)
            .animation(.spring(response: 0.2, dampingFraction: 0.6), value: configuration.isPressed)
    }
}
