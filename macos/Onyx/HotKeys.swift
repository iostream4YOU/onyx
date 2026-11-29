import AppKit
import ApplicationServices

/// Hold-to-talk keys, from anywhere:
///   hold right ⌘   talk to ONYX; let go to send (no pause detection needed, so it's instant)
///   hold right ⌥   dictate: what you say is cleaned up and typed into the app you're in
///   tap right ⌘    open ONYX's panel
/// A key pressed together with another key (right-⌘ C, right-⌥ E) is left alone: that's a shortcut.
/// macOS only delivers keys to other apps' monitors if ONYX is allowed under Accessibility.
final class HotKeys {
    private weak var model: OnyxModel?
    private var monitors: [Any] = []
    private var mode: String?
    private var downAt = Date()
    private var chord = false

    private static let rightCommand: UInt16 = 54
    private static let rightOption: UInt16 = 61
    private static let rightCommandMask: UInt = 0x10  // NX_DEVICERCMDKEYMASK
    private static let rightOptionMask: UInt = 0x40   // NX_DEVICERALTKEYMASK

    init(model: OnyxModel) {
        self.model = model
        let flags: (NSEvent) -> Void = { [weak self] e in self?.flagsChanged(e) }
        let key: (NSEvent) -> Void = { [weak self] _ in self?.otherKey() }
        if let m = NSEvent.addGlobalMonitorForEvents(matching: .flagsChanged, handler: flags) { monitors.append(m) }
        if let m = NSEvent.addLocalMonitorForEvents(matching: .flagsChanged, handler: { e in flags(e); return e }) { monitors.append(m) }
        if let m = NSEvent.addGlobalMonitorForEvents(matching: .keyDown, handler: key) { monitors.append(m) }
        if let m = NSEvent.addLocalMonitorForEvents(matching: .keyDown, handler: { e in key(e); return e }) { monitors.append(m) }
        let trusted = AXIsProcessTrusted()
        Log.write("hotkeys: accessibility trusted = \(trusted)")
        if !trusted {
            DispatchQueue.main.async {
                model.footnote = "Hold-to-talk keys need ONYX allowed in Privacy & Security > Accessibility"
            }
        }
    }

    private func flagsChanged(_ e: NSEvent) {
        let raw = e.modifierFlags.rawValue
        let others = e.modifierFlags.intersection(.deviceIndependentFlagsMask).subtracting([.command, .option, .capsLock, .function, .numericPad])
        switch e.keyCode {
        case Self.rightCommand:
            let down = raw & Self.rightCommandMask != 0
            down ? press("command", clean: others.isEmpty && !e.modifierFlags.contains(.option)) : release("command")
        case Self.rightOption:
            let down = raw & Self.rightOptionMask != 0
            down ? press("dictate", clean: others.isEmpty && !e.modifierFlags.contains(.command)) : release("dictate")
        default:
            if mode != nil { otherKey() }  // another modifier joined in: it's a shortcut
        }
    }

    private func press(_ m: String, clean: Bool) {
        guard mode == nil else { otherKey(); return }
        guard clean else { return }
        mode = m
        chord = false
        downAt = Date()
        model?.pttDown(m)
    }

    private func release(_ m: String) {
        guard mode == m else { return }
        mode = nil
        let held = Date().timeIntervalSince(downAt)
        if chord {
            model?.pttUp(cancel: true)
        } else if held < 0.3 {
            model?.pttUp(cancel: true)
            if m == "command" { Log.write("hotkeys: right-command tap"); model?.toggle() }  // a tap opens the panel
        } else {
            model?.pttUp(cancel: false)
        }
    }

    private func otherKey() {
        guard mode != nil, !chord else { return }
        chord = true
        model?.pttUp(cancel: true)
    }
}
