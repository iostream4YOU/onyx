import SwiftUI

/// The "Apps & actions" page in the expanded notch: what ONYX can do, and the connectors it works with.
struct ActionLibrary: View {
    @ObservedObject var model: OnyxModel
    let choose: (String) -> Void

    private let examples: [String: [String]] = [
        "gmail": ["Any unread email?", "Send a mail to alex@example.com saying we meet on Sunday"],
        "music": ["Play Blinding Lights", "Play my favourites playlist", "Shuffle on", "I love this song"],
        "maps": ["Directions to the airport", "Find coffee near me"],
        "whatsapp": ["Text Mom, I'm on my way", "WhatsApp Rahul saying running late"],
    ]

    private let actions = [
        ("cursorarrow", "Point and ask", "What am I pointing at?"),
        ("selection.pin.in.out", "Edit selection", "Make the selected text more concise."),
        ("text.viewfinder", "Create a prompt", "Turn what’s on my screen into a reusable prompt."),
        ("checklist", "Reminders", "Show my reminders."),
        ("app", "Open an app", "Open Brave."),
        ("note.text", "Notes", "Create a note titled "),
        ("calendar", "Calendar", "What's on my calendar today?"),
        ("folder", "Finder", "List the files in Downloads."),
        ("doc.text", "Google Docs", "Create a Google Doc titled "),
        ("square.stack.3d.up", "Shortcuts", "List my shortcuts."),
    ]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                Text("Connected apps").font(.headline)
                if model.connectors.isEmpty {
                    HStack(spacing: 8) { ProgressView().controlSize(.small); Text("Checking…").foregroundStyle(.secondary) }
                }
                ForEach(model.connectors) { c in
                    ConnectorRow(info: c, examples: examples[c.id] ?? [], choose: choose) { model.setConnector(c.id, $0) }
                }
                Text("On this Mac").font(.headline).padding(.top, 4)
                LazyVGrid(columns: [GridItem(.flexible()), GridItem(.flexible())], spacing: 6) {
                    ForEach(actions, id: \.1) { item in
                        Button { choose(item.2) } label: {
                            Label(item.1, systemImage: item.0)
                                .frame(maxWidth: .infinity, alignment: .leading)
                                .padding(8)
                                .background(.white.opacity(0.07), in: RoundedRectangle(cornerRadius: 9))
                        }.buttonStyle(.plain).help(item.2)
                    }
                }
            }.padding(2)
        }
        .onAppear { model.loadConnectors() }
    }
}

struct ConnectorRow: View {
    var info: ConnectorInfo
    var examples: [String]
    var choose: (String) -> Void
    var toggle: (Bool) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 7) {
            HStack(spacing: 10) {
                icon
                VStack(alignment: .leading, spacing: 1) {
                    HStack(spacing: 6) {
                        Text(info.name).font(.system(size: 13, weight: .semibold))
                        Circle().fill(info.state == "ready" ? Color.green : Color.orange).frame(width: 6, height: 6)
                    }
                    Text(info.enabled ? info.detail : "Off: ONYX won't use \(info.name)")
                        .font(.system(size: 11)).foregroundStyle(.white.opacity(0.5)).lineLimit(2)
                }
                Spacer()
                if info.id == "gmail" && info.state != "ready" {
                    Link("Connect", destination: URL(string: "https://github.com/googleworkspace/cli#authentication")!)
                        .font(.system(size: 11, weight: .semibold))
                }
                Toggle("Use \(info.name)", isOn: Binding(get: { info.enabled }, set: toggle))
                    .labelsHidden().toggleStyle(.switch).controlSize(.mini)
            }
            if info.enabled && !examples.isEmpty {
                ScrollView(.horizontal, showsIndicators: false) {
                    HStack(spacing: 6) {
                        ForEach(examples, id: \.self) { ex in
                            Button { choose(ex) } label: {
                                Text(ex).font(.system(size: 11)).lineLimit(1)
                                    .padding(.horizontal, 9).padding(.vertical, 4)
                                    .background(Capsule().fill(.white.opacity(0.08)))
                            }.buttonStyle(.plain)
                        }
                    }
                }
            }
        }
        .padding(10)
        .background(.white.opacity(0.06), in: RoundedRectangle(cornerRadius: 11))
        .opacity(info.enabled ? 1 : 0.6)
    }

    @ViewBuilder private var icon: some View {
        let paths = ["music": "/System/Applications/Music.app", "maps": "/System/Applications/Maps.app",
                     "whatsapp": "/Applications/WhatsApp.app"]
        if let p = paths[info.id] {
            AppIcon(path: p, size: 28)
        } else {
            GmailBadge(size: 26)
        }
    }
}
