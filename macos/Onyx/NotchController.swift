import AppKit
import Combine
import SwiftUI

/// A borderless panel that sits above the menu bar, centred on the notch.
final class NotchPanel: NSPanel {
    init() {
        super.init(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
        isFloatingPanel = true
        level = NSWindow.Level(rawValue: NSWindow.Level.mainMenu.rawValue + 3)
        collectionBehavior = [.canJoinAllSpaces, .stationary, .fullScreenAuxiliary, .ignoresCycle]
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        isMovable = false
        hidesOnDeactivate = false
        isReleasedWhenClosed = false
        animationBehavior = .none
        ignoresMouseEvents = true
    }

    override var canBecomeKey: Bool { true }
    override var canBecomeMain: Bool { false }
}

struct NotchGeometry {
    let screen: NSScreen
    let notch: CGSize
    let hasNotch: Bool

    static func current() -> NotchGeometry {
        let screen = NSScreen.screens.first(where: { $0.safeAreaInsets.top > 0 }) ?? NSScreen.main ?? NSScreen.screens[0]
        if screen.safeAreaInsets.top > 0, let l = screen.auxiliaryTopLeftArea, let r = screen.auxiliaryTopRightArea {
            return NotchGeometry(screen: screen,
                                 notch: CGSize(width: screen.frame.width - l.width - r.width, height: screen.safeAreaInsets.top),
                                 hasNotch: true)
        }
        // No notch (external display or older Mac): use a slot under the menu bar's centre.
        return NotchGeometry(screen: screen, notch: CGSize(width: 190, height: NSStatusBar.system.thickness + 2), hasNotch: false)
    }
}

/// Owns the panel: sizes it to the current state, and opens it when the notch is clicked.
final class NotchController {
    private let model: OnyxModel
    private let panel = NotchPanel()
    private var geo = NotchGeometry.current()
    private var bag = Set<AnyCancellable>()
    private var monitors: [Any] = []
    private var shrink: DispatchWorkItem?
    private let margin: CGFloat = 30  // room for the shadow around the open panel

    init(model: OnyxModel) {
        self.model = model
        model.notchSize = geo.notch
        model.hasNotch = geo.hasNotch
        let host = NSHostingView(rootView: NotchView(model: model))
        host.sizingOptions = []  // we size the window ourselves
        host.wantsLayer = true
        host.layer?.backgroundColor = NSColor.clear.cgColor
        panel.contentView = host
        panel.setFrame(frame(for: collapsedWindowSize), display: true)
        panel.orderFrontRegardless()

        // @Published fires in willSet: resize on the next run-loop turn, after the value has changed,
        // otherwise SwiftUI lays out synchronously with the old state and keeps it.
        model.$expanded.removeDuplicates().receive(on: DispatchQueue.main).sink { [weak self] open in
            self?.apply(open: open)
        }.store(in: &bag)

        // Clicks outside ONYX's own windows: notch click opens, anything else closes.
        if let m = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown], handler: { [weak self] _ in
            self?.globalClick(at: NSEvent.mouseLocation)
        }) { monitors.append(m) }
        // Hovering over the closed notch makes it swell slightly, so it's clearly clickable.
        if let m = NSEvent.addGlobalMonitorForEvents(matching: [.mouseMoved], handler: { [weak self] _ in
            guard let self else { return }
            let over = !self.model.expanded && self.notchHitRect.contains(NSEvent.mouseLocation)
            if over != self.model.peek { self.model.peek = over }
        }) { monitors.append(m) }
        // Dragging a file onto the closed notch opens the panel so it can be dropped there.
        if let m = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDragged], handler: { [weak self] _ in
            guard let self, !self.model.expanded else { return }
            let p = NSEvent.mouseLocation
            let near = self.notchHitRect.insetBy(dx: -40, dy: -30).contains(p)
            let types = NSPasteboard(name: .drag).types ?? []
            if near && types.contains(.fileURL) { self.model.expand(focus: false) }
        }) { monitors.append(m) }
        // Escape closes the panel while it has focus.
        if let m = NSEvent.addLocalMonitorForEvents(matching: [.keyDown], handler: { [weak self] event in
            guard let self, self.model.expanded else { return event }
            let cmd = event.modifierFlags.contains(.command)
            if event.keyCode == 53 { self.model.collapse(); return nil }                  // Esc
            if cmd && event.charactersIgnoringModifiers == "k" { self.model.clearConversation(); return nil }
            if cmd && event.charactersIgnoringModifiers == "v" && self.model.pasteFromClipboard() { return nil }  // images/files
            if cmd && event.charactersIgnoringModifiers == "o" { self.model.choose(); return nil }
            return event
        }) { monitors.append(m) }

        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self else { return }
            self.geo = NotchGeometry.current()
            self.model.notchSize = self.geo.notch
            self.model.hasNotch = self.geo.hasNotch
            self.panel.setFrame(self.frame(for: self.model.expanded ? self.expandedWindowSize : self.collapsedWindowSize), display: true)
        }
    }

    private var collapsedWindowSize: CGSize {
        // Wide enough for the "wings" shown while ONYX works in the background.
        CGSize(width: geo.notch.width + 2 * 62 + 2 * OnyxModel.ear, height: geo.notch.height + 14)  // + room for the hover peek and glow
    }

    private var expandedWindowSize: CGSize {
        CGSize(width: OnyxModel.expandedSize.width + 2 * margin, height: OnyxModel.expandedSize.height + margin)
    }

    private func frame(for size: CGSize) -> NSRect {
        let f = geo.screen.frame
        return NSRect(x: f.midX - size.width / 2, y: f.maxY - size.height, width: size.width, height: size.height)
    }

    /// The notch, padded slightly so a click on its edge still counts.
    private var notchHitRect: NSRect {
        let f = geo.screen.frame
        let w = geo.notch.width + 16, h = geo.notch.height + 6
        return NSRect(x: f.midX - w / 2, y: f.maxY - h, width: w, height: h)
    }

    private func globalClick(at point: NSPoint) {
        Log.write("click \(point) notch=\(notchHitRect.contains(point))")
        if notchHitRect.contains(point) {
            model.toggle()
        } else if model.expanded && !panel.frame.contains(point) {
            model.collapse()
        }
    }

    private func apply(open: Bool) {
        Log.write("apply open=\(open)")
        shrink?.cancel()
        if open {
            panel.setFrame(frame(for: expandedWindowSize), display: true)
            panel.ignoresMouseEvents = false
            if model.wantsFocus {
                NSApp.activate(ignoringOtherApps: true)
                panel.makeKeyAndOrderFront(nil)
            } else {
                panel.orderFrontRegardless()
            }
        } else {
            panel.ignoresMouseEvents = true
            if NSApp.isActive { NSApp.deactivate() }  // hand focus back to the app you were using
            // Let the closing animation finish before shrinking the window to the notch.
            let work = DispatchWorkItem { [weak self] in
                guard let self, !self.model.expanded else { return }
                self.panel.setFrame(self.frame(for: self.collapsedWindowSize), display: true)
            }
            shrink = work
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5, execute: work)
        }
    }
}
