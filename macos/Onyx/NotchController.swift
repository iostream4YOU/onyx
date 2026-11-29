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
        acceptsMouseMovedEvents = true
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

/// Owns the panel.
///
/// The window never changes size: it is as big as the largest state and transparent, and the
/// black island springs around inside it. Resizing a window during an animation is what makes
/// notch apps stutter; this way every frame is pure SwiftUI. Clicks pass through everywhere
/// except over the island itself (the panel ignores the mouse until the pointer is over it).
final class NotchController {
    private let model: OnyxModel
    private let panel = NotchPanel()
    private var geo = NotchGeometry.current()
    private var bag = Set<AnyCancellable>()
    private var monitors: [Any] = []
    private var hotKeys: HotKeys?
    private let margin: CGFloat = 30  // room for the shadow and glow around the island

    init(model: OnyxModel) {
        self.model = model
        model.notchSize = geo.notch
        model.hasNotch = geo.hasNotch
        let host = NSHostingView(rootView: NotchView(model: model))
        host.sizingOptions = []  // we size the window ourselves
        host.wantsLayer = true
        host.layer?.backgroundColor = NSColor.clear.cgColor
        panel.contentView = host
        panel.setFrame(windowFrame, display: true)
        panel.orderFrontRegardless()

        // @Published fires in willSet: act on the next run-loop turn, after the value has changed.
        model.$expanded.removeDuplicates().receive(on: DispatchQueue.main).sink { [weak self] open in
            self?.apply(open: open)
        }.store(in: &bag)
        model.$island.receive(on: DispatchQueue.main).sink { [weak self] _ in
            self?.updatePointer(NSEvent.mouseLocation)
        }.store(in: &bag)

        // Clicks outside ONYX's own windows: notch click opens, anything else closes the panel.
        if let m = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown], handler: { [weak self] _ in
            self?.globalClick(at: NSEvent.mouseLocation)
        }) { monitors.append(m) }
        // Track the pointer everywhere: over the island the panel takes clicks, elsewhere they pass through.
        if let m = NSEvent.addGlobalMonitorForEvents(matching: [.mouseMoved], handler: { [weak self] _ in
            self?.updatePointer(NSEvent.mouseLocation)
        }) { monitors.append(m) }
        if let m = NSEvent.addLocalMonitorForEvents(matching: [.mouseMoved], handler: { [weak self] event in
            self?.updatePointer(NSEvent.mouseLocation)
            return event
        }) { monitors.append(m) }
        // Dragging a file onto the closed notch opens the panel so it can be dropped there.
        if let m = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDragged], handler: { [weak self] _ in
            guard let self, !self.model.expanded else { return }
            let p = NSEvent.mouseLocation
            let near = self.notchHitRect.insetBy(dx: -40, dy: -30).contains(p)
            let types = NSPasteboard(name: .drag).types ?? []
            if near && types.contains(.fileURL) { self.model.expand(focus: false) }
        }) { monitors.append(m) }
        // Keys while the panel has focus.
        if let m = NSEvent.addLocalMonitorForEvents(matching: [.keyDown], handler: { [weak self] event in
            guard let self, self.model.expanded else { return event }
            let cmd = event.modifierFlags.contains(.command)
            if event.keyCode == 53 { self.model.collapse(); return nil }                  // Esc
            if cmd && event.charactersIgnoringModifiers == "k" { self.model.clearConversation(); return nil }
            if cmd && event.charactersIgnoringModifiers == "v" && self.model.pasteFromClipboard() { return nil }  // images/files
            if cmd && event.charactersIgnoringModifiers == "o" { self.model.choose(); return nil }
            return event
        }) { monitors.append(m) }

        hotKeys = HotKeys(model: model)
        model.nowPlaying = NowPlaying(model: model)
        DispatchQueue.main.asyncAfter(deadline: .now() + 2) { model.audio.prewarm() }

        NotificationCenter.default.addObserver(forName: NSApplication.didChangeScreenParametersNotification, object: nil, queue: .main) { [weak self] _ in
            guard let self else { return }
            self.geo = NotchGeometry.current()
            self.model.notchSize = self.geo.notch
            self.model.hasNotch = self.geo.hasNotch
            self.panel.setFrame(self.windowFrame, display: true)
        }
    }

    private var windowFrame: NSRect {
        let f = geo.screen.frame
        let w = OnyxModel.expandedSize.width + 2 * margin, h = OnyxModel.expandedSize.height + margin
        return NSRect(x: f.midX - w / 2, y: f.maxY - h, width: w, height: h)
    }

    /// The island as it is now, in screen coordinates (slightly padded so its edge still counts).
    private var islandRect: NSRect {
        let f = geo.screen.frame
        let s = model.shapeSize
        return NSRect(x: f.midX - s.width / 2 - 4, y: f.maxY - s.height - 4, width: s.width + 8, height: s.height + 4)
    }

    /// The notch, padded slightly so a click on its edge still counts.
    private var notchHitRect: NSRect {
        let f = geo.screen.frame
        let w = geo.notch.width + 16, h = geo.notch.height + 6
        return NSRect(x: f.midX - w / 2, y: f.maxY - h, width: w, height: h)
    }

    private func updatePointer(_ p: NSPoint) {
        model.gaze.lookAt(p, from: model.irisCenter(in: geo.screen.frame))
        let overIsland = islandRect.contains(p)
        let takesClicks = overIsland
        if panel.ignoresMouseEvents == takesClicks { panel.ignoresMouseEvents = !takesClicks }
        let peek = !model.expanded && notchHitRect.contains(p) && (model.island == .idle || model.island == .peek)
        if peek != model.peek { model.peek = peek }
        if model.hovering != overIsland { model.hovering = overIsland }
    }

    private func globalClick(at point: NSPoint) {
        if notchHitRect.contains(point) && !model.expanded {
            model.expand(focus: true, why: "notch click")
        } else if model.expanded && !islandRect.contains(point) {
            model.collapse()
        }
    }

    private func apply(open: Bool) {
        Log.write("apply open=\(open)")
        if open {
            panel.ignoresMouseEvents = false
            if model.wantsFocus {
                NSApp.activate(ignoringOtherApps: true)
                panel.makeKeyAndOrderFront(nil)
            } else {
                panel.orderFrontRegardless()
            }
        } else {
            if NSApp.isActive { NSApp.deactivate() }  // hand focus back to the app you were using
            updatePointer(NSEvent.mouseLocation)
        }
    }
}
