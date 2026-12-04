import AppKit
import ApplicationServices

/// Hold-to-talk keys, from anywhere:
///   hold right ⌘   talk to ONYX; let go to send (no pause detection needed, so it's instant)
///   hold right ⌥   dictate: what you say is cleaned up and typed into the app you're in
///   tap right ⌘    open ONYX's panel
/// A key pressed together with another key (right-⌘ C, right-⌥ E) is left alone: that's a shortcut.
///
/// Keys are read with a listen-only Quartz event tap (it can't change or block anything you type,
/// and only modifier keys are inspected). macOS requires Accessibility and Input Monitoring for it.
final class HotKeys {
    private weak var model: OnyxModel?
    private var tap: CFMachPort?
    private var tapThread: Thread?
    private var monitors: [Any] = []
    private var mode: String?
    private var downAt = Date()
    private var chord = false

    private static let rightCommand: UInt16 = 54
    private static let rightOption: UInt16 = 61
    private static let rightCommandMask: UInt64 = 0x10  // NX_DEVICERCMDKEYMASK
    private static let rightOptionMask: UInt64 = 0x40   // NX_DEVICERALTKEYMASK

    init(model: OnyxModel) {
        self.model = model
        let trusted = AXIsProcessTrusted()
        let listen = CGPreflightListenEventAccess()
        if !listen { _ = CGRequestListenEventAccess() }  // macOS shows its own prompt; the user decides
        let tapped = installTap()
        if !tapped { installMonitors() }
        Log.write("hotkeys: accessibility \(trusted), input monitoring \(listen), \(tapped ? "event tap" : "AppKit monitors (no event tap)")")
        if !trusted || !listen {
            DispatchQueue.main.async {
                model.footnote = "Hold-to-talk keys need ONYX allowed in Privacy & Security > Accessibility and Input Monitoring"
            }
        }
    }

    // MARK: event sources

    private func installTap() -> Bool {
        let mask = (1 << CGEventType.flagsChanged.rawValue) | (1 << CGEventType.keyDown.rawValue)
        let callback: CGEventTapCallBack = { _, type, event, info in
            guard let info else { return Unmanaged.passUnretained(event) }
            let me = Unmanaged<HotKeys>.fromOpaque(info).takeUnretainedValue()
            switch type {
            case .tapDisabledByTimeout, .tapDisabledByUserInput:
                if let tap = me.tap { CGEvent.tapEnable(tap: tap, enable: true) }
                DispatchQueue.main.async { me.tapWasOff(type == .tapDisabledByTimeout ? "timeout" : "user input") }
            case .keyDown:
                DispatchQueue.main.async { me.otherKey() }
            case .flagsChanged:
                let key = UInt16(event.getIntegerValueField(.keyboardEventKeycode))
                let raw = event.flags.rawValue
                DispatchQueue.main.async { me.flagsChanged(key: key, raw: raw) }
            default:
                break
            }
            return Unmanaged.passUnretained(event)
        }
        guard let tap = CGEvent.tapCreate(tap: .cgSessionEventTap, place: .headInsertEventTap, options: .listenOnly,
                                          eventsOfInterest: CGEventMask(mask), callback: callback,
                                          userInfo: Unmanaged.passUnretained(self).toOpaque()) else { return false }
        // The tap gets its own thread and run loop. On the main thread, a busy moment (a big UI update while
        // another app launches) can make macOS switch the tap off for a while, and a key release that
        // arrives then is lost, leaving ONYX listening with the key already up.
        let source = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, tap, 0)
        self.tap = tap
        let thread = Thread {
            CFRunLoopAddSource(CFRunLoopGetCurrent(), source, .commonModes)
            CGEvent.tapEnable(tap: tap, enable: true)
            CFRunLoopRun()
        }
        thread.name = "onyx-hotkeys"
        thread.qualityOfService = .userInteractive
        thread.start()
        tapThread = thread
        return true
    }

    /// macOS switched the tap off for a moment, so a key release may have been missed: if the held talk key
    /// isn't actually down any more, finish as if it had been released.
    private func tapWasOff(_ why: String) {
        Log.write("hotkeys: event tap was switched off (\(why)), back on")
        guard let mode else { return }
        let flags = CGEventSource.flagsState(.combinedSessionState).rawValue
        let mask = mode == "command" ? Self.rightCommandMask : Self.rightOptionMask
        if flags & mask == 0 { release(mode) }
    }

    private func installMonitors() {
        let flags: (NSEvent) -> Void = { [weak self] e in
            self?.flagsChanged(key: e.keyCode, raw: UInt64(e.modifierFlags.rawValue))
        }
        let key: (NSEvent) -> Void = { [weak self] _ in self?.otherKey() }
        if let m = NSEvent.addGlobalMonitorForEvents(matching: .flagsChanged, handler: flags) { monitors.append(m) }
        if let m = NSEvent.addLocalMonitorForEvents(matching: .flagsChanged, handler: { e in flags(e); return e }) { monitors.append(m) }
        if let m = NSEvent.addGlobalMonitorForEvents(matching: .keyDown, handler: key) { monitors.append(m) }
        if let m = NSEvent.addLocalMonitorForEvents(matching: .keyDown, handler: { e in key(e); return e }) { monitors.append(m) }
    }

    // MARK: logic

    private func flagsChanged(key: UInt16, raw: UInt64) {
        let shift: UInt64 = 0x20000, control: UInt64 = 0x40000, option: UInt64 = 0x80000, command: UInt64 = 0x100000
        switch key {
        case Self.rightCommand:
            let down = raw & Self.rightCommandMask != 0
            down ? press("command", clean: raw & (shift | control | option) == 0) : release("command")
        case Self.rightOption:
            let down = raw & Self.rightOptionMask != 0
            down ? press("dictate", clean: raw & (shift | control | command) == 0) : release("dictate")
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
        Log.write("hotkeys: \(m) key down")
        model?.pttDown(m)
    }

    private func release(_ m: String) {
        guard mode == m else { return }
        mode = nil
        let held = Date().timeIntervalSince(downAt)
        Log.write(String(format: "hotkeys: %@ key up after %.2f s%@", m, held, chord ? " (shortcut)" : ""))
        if chord {
            model?.pttUp(cancel: true)
        } else if held < 0.3 {
            model?.pttUp(cancel: true)
            if m == "command" { model?.toggle() }  // a tap opens the panel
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
