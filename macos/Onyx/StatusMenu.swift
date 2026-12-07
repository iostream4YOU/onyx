import AppKit
import ServiceManagement

/// ONYX's menu bar button: a tiny pair of eyes. Click it for a menu to open ONYX, talk to it,
/// change the main settings, start it at login, or quit.
final class StatusMenu: NSObject, NSMenuDelegate {
    private let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
    private weak var model: OnyxModel?

    init(model: OnyxModel) {
        self.model = model
        super.init()
        if let button = item.button {
            button.image = Self.eyesIcon()
            button.toolTip = "ONYX"
            button.setAccessibilityLabel("ONYX")
        }
        let menu = NSMenu()
        menu.delegate = self
        item.menu = menu
    }

    /// ONYX's face in miniature: a little notch-shaped pill with the two eyes cut out. A template
    /// image, so macOS tints it for light and dark menu bars.
    static func eyesIcon() -> NSImage {
        let img = NSImage(size: NSSize(width: 20, height: 18), flipped: false) { _ in
            guard let ctx = NSGraphicsContext.current?.cgContext else { return false }
            NSColor.black.setFill()
            NSBezierPath(roundedRect: NSRect(x: 1.5, y: 3.5, width: 17, height: 11), xRadius: 5.5, yRadius: 5.5).fill()
            ctx.setBlendMode(.clear)  // punch the eyes out of the pill
            NSBezierPath(roundedRect: NSRect(x: 6.3, y: 6.2, width: 2.6, height: 5.6), xRadius: 1.3, yRadius: 1.3).fill()
            NSBezierPath(roundedRect: NSRect(x: 11.1, y: 6.2, width: 2.6, height: 5.6), xRadius: 1.3, yRadius: 1.3).fill()
            return true
        }
        img.isTemplate = true
        return img
    }

    /// Development check: build the menu and log what it contains.
    func describe() -> String {
        let m = NSMenu()
        menuNeedsUpdate(m)
        return m.items.map { $0.isSeparatorItem ? "—" : "\($0.title)\($0.state == .on ? " ✓" : "")\($0.isEnabled && $0.action != nil ? "" : " (label)")" }
            .joined(separator: " | ")
    }

    // MARK: menu

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        guard let model else { return }

        let status = NSMenuItem(title: model.ready ? "ONYX · \(model.stateLabel)" : "ONYX · \(model.detail)", action: nil, keyEquivalent: "")
        status.isEnabled = false
        menu.addItem(status)
        menu.addItem(.separator())

        menu.addItem(entry("Open ONYX", #selector(open), key: ""))
        menu.addItem(entry("Open Hub…", #selector(openHub), key: ","))
        menu.addItem(entry("Talk to ONYX", #selector(talk), key: ""))
        let hint = NSMenuItem(title: "Hold right ⌘ to talk · right ⌥ to dictate", action: nil, keyEquivalent: "")
        hint.isEnabled = false
        menu.addItem(hint)
        menu.addItem(.separator())

        menu.addItem(toggle("Speak Replies", on: model.speak, #selector(toggleSpeak)))
        menu.addItem(toggle("Listen for “Onyx”", on: model.handsFree, #selector(toggleWake)))
        menu.addItem(toggle("See My Screen Live", on: model.screenOn, #selector(toggleScreen)))
        menu.addItem(toggle("Open at Login", on: SMAppService.mainApp.status == .enabled, #selector(toggleLogin)))
        menu.addItem(.separator())

        menu.addItem(entry("Undo Last Action", #selector(undo), key: ""))
        menu.addItem(.separator())
        menu.addItem(entry("Quit ONYX", #selector(quit), key: "q"))
    }

    private func entry(_ title: String, _ action: Selector, key: String) -> NSMenuItem {
        let i = NSMenuItem(title: title, action: action, keyEquivalent: key)
        i.target = self
        return i
    }

    private func toggle(_ title: String, on: Bool, _ action: Selector) -> NSMenuItem {
        let i = entry(title, action, key: "")
        i.state = on ? .on : .off
        return i
    }

    // MARK: actions

    @objc private func open() { model?.expand(focus: true, why: "menu bar") }
    @objc private func talk() { model?.listen() }
    @objc private func openHub() { model?.openHub?() }
    @objc private func undo() { model?.undo() }
    @objc private func toggleSpeak() { if let m = model { m.setToggle("speak", !m.speak) } }
    @objc private func toggleWake() { if let m = model { m.setToggle("hands_free", !m.handsFree) } }
    @objc private func toggleScreen() { if let m = model { m.setToggle("screen", !m.screenOn) } }

    @objc private func toggleLogin() {
        do {
            if SMAppService.mainApp.status == .enabled {
                try SMAppService.mainApp.unregister()
            } else {
                try SMAppService.mainApp.register()
            }
        } catch {
            Log.write("login item: \(error.localizedDescription)")
            model?.footnote = "Couldn't change Open at Login: \(error.localizedDescription)"
        }
    }

    @objc private func quit() {
        Log.write("quit from the menu bar")
        NSApp.terminate(nil)
    }
}
