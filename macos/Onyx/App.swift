import AppKit
import SwiftUI

/// ONYX lives in the MacBook notch. No Dock icon: click the notch, hold right ⌘, say "Onyx", or open
/// a onyx:// link, and it grows out of the notch. A small pair of eyes in the menu bar has the menu (and Quit).
@main
final class AppDelegate: NSObject, NSApplicationDelegate {
    static func main() {
        let app = NSApplication.shared
        let delegate = AppDelegate()
        app.delegate = delegate
        app.setActivationPolicy(.accessory)
        app.run()
    }

    let model = OnyxModel()
    var controller: NotchController!
    var backend: Backend!
    var statusMenu: StatusMenu!
    var hub: HubController!

    func applicationWillFinishLaunching(_ notification: Notification) {
        signal(SIGPIPE, SIG_IGN)
        NSAppleEventManager.shared().setEventHandler(
            self, andSelector: #selector(handleURL(_:withReply:)),
            forEventClass: AEEventClass(kInternetEventClass), andEventID: AEEventID(kAEGetURL))
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        backend = Backend(model: model)
        model.backend = backend
        controller = NotchController(model: model)
        statusMenu = StatusMenu(model: model)
        hub = HubController(model: model)
        model.openHub = { [weak self] in self?.hub.show() }
        backend.start()
    }

    func applicationWillTerminate(_ notification: Notification) {
        backend.stop()
    }

    /// onyx://open · onyx://close · onyx://listen · onyx://ask?q=... · onyx://quit
    /// (handy for Shortcuts, Raycast or a keyboard shortcut)
    @objc func handleURL(_ event: NSAppleEventDescriptor, withReply reply: NSAppleEventDescriptor) {
        guard let raw = event.paramDescriptor(forKeyword: AEKeyword(keyDirectObject))?.stringValue,
              let url = URLComponents(string: raw) else { return }
        Log.write("url \(raw)")
        switch url.host ?? "" {
        case "open": model.expand(focus: true)
        case "close": model.collapse()
        case "hub":
            let page = HubPage.allCases.first { $0.rawValue.lowercased() == url.path.trimmingCharacters(in: CharacterSet(charactersIn: "/")).lowercased() } ?? .home
            hub.show(page: page)
        case "listen": model.listen()
        case "ask":
            if let q = url.queryItems?.first(where: { $0.name == "q" })?.value {
                model.ask(q)  // the island shows progress and the answer; click it for the full panel
            }
        case "quit": NSApp.terminate(nil)
        case "menu":  // development only: log the menu bar menu
            guard ProcessInfo.processInfo.environment["ONYX_DEV"] == "1" else { return }
            Log.write("menu: \(statusMenu.describe())")
        case "dev":  // development only: pass a command to the engine
            guard ProcessInfo.processInfo.environment["ONYX_DEV"] == "1" else { return }
            var cmd: [String: Any] = [:]
            for item in url.queryItems ?? [] { cmd[item.name == "cmd" ? "type" : item.name] = item.value ?? "" }
            backend.send(cmd)
        case "preview":  // development only: replay a scripted UI sequence (nothing runs)
            guard ProcessInfo.processInfo.environment["ONYX_DEV"] == "1" else { return }
            model.preview(url.queryItems?.first(where: { $0.name == "kind" })?.value ?? "voice")
        default: model.toggle()
        }
    }
}
