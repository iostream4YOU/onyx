"""Live screen awareness.

A ScreenCaptureKit stream stays open in the background. macOS delivers a frame
only when something on screen actually changes, straight into memory (no files,
no screenshots). A worker reads the newest frame with Apple Vision at most once
every `min_interval` seconds and keeps:

  * the current screen state: visible windows front to back, and the text in each
  * a timeline of what changed: app switches and new text that appeared

so "what's on my screen?" is answered from memory instantly, and "what was that
error a minute ago?" works too.

Privacy: password managers are excluded from the stream at capture time (their
pixels never reach Onyx), and text inside any private app's window is dropped.
Only recognised text is kept, in RAM, for `history_minutes`. Nothing is written
to disk or sent anywhere.
"""

from __future__ import annotations

import collections
import threading
import time
from dataclasses import dataclass

import objc
import ScreenCaptureKit  # noqa: F401  (loads the framework so its protocols can be found)
from Foundation import NSObject

from onyx.vision.layout import SKIP_OWNERS, Line, Window, describe, group_by_window, to_lines
from onyx.vision.ocr import recognize

PRIVATE_APPS = {
    "1Password", "1Password 7", "Bitwarden", "Keychain Access", "Passwords", "Dashlane", "LastPass",
    "KeePassXC", "Enpass", "Proton Pass", "NordPass",
}
PERMISSION_MSG = (
    "Onyx needs Screen Recording permission to see your screen live. Turn it on in System Settings > "
    "Privacy & Security > Screen & System Audio Recording for the app you run Onyx from, then restart Onyx."
)


def has_permission() -> bool:
    import Quartz

    return bool(Quartz.CGPreflightScreenCaptureAccess())


def request_permission() -> None:
    import Quartz

    Quartz.CGRequestScreenCaptureAccess()  # shows the macOS prompt the first time only


def frontmost_app() -> str:
    from AppKit import NSWorkspace

    a = NSWorkspace.sharedWorkspace().frontmostApplication()
    return str(a.localizedName()) if a else ""


def visible_windows() -> list[Window]:
    """On-screen app windows, front to back."""
    import Quartz

    opts = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    out: list[Window] = []
    for w in Quartz.CGWindowListCopyWindowInfo(opts, Quartz.kCGNullWindowID) or []:
        if w.get("kCGWindowLayer", 0) != 0 or float(w.get("kCGWindowAlpha", 1)) == 0:
            continue
        owner = str(w.get("kCGWindowOwnerName") or "")
        b = w.get("kCGWindowBounds") or {}
        if owner in SKIP_OWNERS or b.get("Width", 0) < 80 or b.get("Height", 0) < 60:
            continue
        out.append(Window(owner, str(w.get("kCGWindowName") or ""), b["X"], b["Y"], b["Width"], b["Height"]))
    return out


@dataclass
class ScreenState:
    ts: float
    front_app: str
    windows: list[Window]
    lines: list[Line]
    size: tuple[float, float]
    ocr_ms: float


_ACTIVE: "ScreenWatcher | None" = None


class _StreamOutput(NSObject, protocols=[objc.protocolNamed("SCStreamOutput")]):
    def stream_didOutputSampleBuffer_ofType_(self, stream, sbuf, otype):
        w = _ACTIVE
        if w is None or otype != 0:  # 0 = SCStreamOutputTypeScreen
            return
        try:
            import CoreMedia
            import ScreenCaptureKit as SCK

            att = CoreMedia.CMSampleBufferGetSampleAttachmentsArray(sbuf, False)
            if att:
                status = att[0].objectForKey_(SCK.SCStreamFrameInfoStatus)
                if status is not None and int(status) != SCK.SCFrameStatusComplete:
                    return  # idle/blank frame: nothing changed
            pb = CoreMedia.CMSampleBufferGetImageBuffer(sbuf)
            if pb is not None:
                w._on_frame(pb)
        except Exception as e:  # never let an exception escape into the capture queue
            w.error = f"frame: {e}"


class _StreamDelegate(NSObject, protocols=[objc.protocolNamed("SCStreamDelegate")]):
    def stream_didStopWithError_(self, stream, error):
        w = _ACTIVE
        if w is not None:
            w.running = False
            w.error = str(error.localizedDescription()) if error is not None else "stream stopped"


def _wait(fn, timeout: float, what: str):
    done = threading.Event()
    box: dict = {}

    def handler(*args):
        box["args"] = args
        done.set()

    fn(handler)
    if not done.wait(timeout):
        raise RuntimeError(f"macOS didn't answer while {what} (is a permission prompt open?)")
    return box["args"]


class ScreenWatcher:
    def __init__(self, fps: int = 2, min_interval: float = 1.5, history_minutes: float = 15, accurate: bool = True,
                 private_apps: set[str] | None = None) -> None:
        self.fps = fps
        self.min_interval = min_interval
        self.history_s = history_minutes * 60
        self.accurate = accurate
        self.private_apps = set(private_apps or PRIVATE_APPS)
        self.state: ScreenState | None = None
        self.events: collections.deque[tuple[float, str]] = collections.deque(maxlen=400)
        self.size = (0.0, 0.0)
        self.running = False
        self.error = ""
        self.frames = 0
        self.ocr_runs = 0
        self.first_state = threading.Event()
        self._pending = None
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._stream = None

    # ------------------------------------------------------------------ lifecycle

    def start(self, timeout: float = 10) -> None:
        global _ACTIVE
        if self.running:
            return
        if not has_permission():
            request_permission()
            raise PermissionError(PERMISSION_MSG)
        import CoreMedia
        import dispatch
        import Quartz
        import ScreenCaptureKit as SCK

        content, err = _wait(
            lambda h: SCK.SCShareableContent.getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(True, True, h),
            timeout, "listing displays",
        )
        if err is not None or content is None:
            raise PermissionError(PERMISSION_MSG)
        displays = list(content.displays())
        main = Quartz.CGMainDisplayID()
        display = next((d for d in displays if d.displayID() == main), displays[0])
        # Private apps are removed from the stream itself: their pixels never reach us.
        excluded = [a for a in content.applications() if str(a.applicationName()) in self.private_apps]
        filt = SCK.SCContentFilter.alloc().initWithDisplay_excludingApplications_exceptingWindows_(display, excluded, [])

        cfg = SCK.SCStreamConfiguration.alloc().init()
        cfg.setWidth_(int(display.width()))  # points, not Retina pixels: 4x less work, still readable
        cfg.setHeight_(int(display.height()))
        cfg.setMinimumFrameInterval_(CoreMedia.CMTimeMake(1, self.fps))
        cfg.setQueueDepth_(4)
        cfg.setShowsCursor_(False)
        cfg.setPixelFormat_(1111970369)  # kCVPixelFormatType_32BGRA
        self.size = (float(display.width()), float(display.height()))

        _ACTIVE = self
        self._output = _StreamOutput.alloc().init()
        self._delegate = _StreamDelegate.alloc().init()
        self._queue = dispatch.dispatch_queue_create(b"onyx.screen", None)
        self._stream = SCK.SCStream.alloc().initWithFilter_configuration_delegate_(filt, cfg, self._delegate)
        ok, err = self._stream.addStreamOutput_type_sampleHandlerQueue_error_(self._output, 0, self._queue, None)
        if not ok:
            raise RuntimeError(f"Couldn't attach to the screen stream: {err}")
        (err,) = _wait(self._stream.startCaptureWithCompletionHandler_, timeout, "starting the screen stream")
        if err is not None:
            raise RuntimeError(f"Couldn't start the screen stream: {err.localizedDescription()}")
        self.running = True
        self.error = ""
        self._stop.clear()
        threading.Thread(target=self._loop, daemon=True, name="onyx-screen").start()

    def stop(self) -> None:
        if not self.running or self._stream is None:
            return
        try:
            _wait(self._stream.stopCaptureWithCompletionHandler_, 5, "stopping the screen stream")
        finally:
            self.running = False
            self._stop.set()
            self._wake.set()

    def ensure_running(self) -> None:
        if not self.running:
            self.start()

    # ------------------------------------------------------------------ frames

    def _on_frame(self, pixel_buffer) -> None:  # called on the capture queue
        with self._lock:
            self._pending = pixel_buffer
        self.frames += 1
        self._wake.set()

    def _loop(self) -> None:
        last = 0.0
        while not self._stop.is_set():
            self._wake.wait(0.5)
            self._wake.clear()
            if self._stop.is_set():
                break
            wait = self.min_interval - (time.perf_counter() - last)
            if wait > 0:
                time.sleep(wait)  # newer frames keep replacing the pending one meanwhile
            with self._lock:
                pb, self._pending = self._pending, None
            if pb is None:
                continue
            last = time.perf_counter()
            with objc.autorelease_pool():
                try:
                    self._process(pb)
                except Exception as e:
                    self.error = f"read: {e}"

    def _process(self, pb) -> None:
        front = frontmost_app()
        windows = visible_windows()
        if front in self.private_apps:
            self.update(ScreenState(time.time(), front, windows, [], self.size, 0.0))
            return
        t0 = time.perf_counter()
        raw = recognize(pb, accurate=self.accurate)
        ms = (time.perf_counter() - t0) * 1000
        self.ocr_runs += 1
        self.update(ScreenState(time.time(), front, windows, to_lines(raw, *self.size), self.size, ms))

    # ------------------------------------------------------------------ state + timeline

    def update(self, new: ScreenState) -> None:
        """Install a new screen state and log what changed. Public so tests can drive it."""
        # Drop any text that sits inside a private app's window (e.g. opened after the stream started).
        private = [w for w in new.windows if w.app in self.private_apps]
        if private:
            new.lines = [l for l in new.lines if not any(w.contains(l.x + l.w / 2, l.y + l.h / 2) for w in private)]
        prev = self.state
        label = new.windows[0].label if new.windows else new.front_app
        prev_label = (prev.windows[0].label if prev.windows else prev.front_app) if prev else None
        if label and label != prev_label:
            self._event(new.ts, f"Looking at {label}")
        if prev is not None:
            seen = {l.text for l in prev.lines}
            fresh = [l for l in new.lines if l.text not in seen and len(l.text) >= 4]
            if len(fresh) >= 3 or any(len(l.text) > 25 for l in fresh):
                for glabel, ls in group_by_window(fresh, new.windows)[:2]:
                    ls = sorted(ls, key=lambda l: (l.y, l.x))
                    self._event(new.ts, f"New in {glabel}: " + " | ".join(l.text for l in ls[:8])[:300])
        self.state = new
        self.first_state.set()

    def _event(self, ts: float, text: str) -> None:
        self.events.append((ts, text))
        while self.events and ts - self.events[0][0] > self.history_s:
            self.events.popleft()

    def describe_now(self, scope: str = "all") -> str:
        s = self.state
        if s is None:
            return "I'm still reading the screen; ask again in a second."
        age = time.time() - s.ts
        note = f"\n[live view, last change read {age:.0f}s ago]"
        if s.front_app in self.private_apps:
            return f"The front app is {s.front_app}, which is private, so I don't read it." + note
        return describe(s.lines, s.windows, s.size, scope) + note

    def timeline(self, minutes: float = 5, limit: int = 2800) -> str:
        cutoff = time.time() - minutes * 60
        rows = [f"[{time.strftime('%H:%M:%S', time.localtime(ts))}] {t}" for ts, t in self.events if ts >= cutoff]
        if not rows:
            return f"Nothing changed on screen in the last {minutes:g} minutes."
        text = "\n".join(rows)
        return text if len(text) <= limit else "[...]\n" + text[-limit:]  # keep the newest

    def status(self) -> str:
        if not self.running:
            return f"off{' (' + self.error + ')' if self.error else ''}"
        ms = f", last read {self.state.ocr_ms:.0f} ms" if self.state else ""
        return f"live ({self.frames} frames, {self.ocr_runs} reads{ms})"


_watcher: ScreenWatcher | None = None


def get_watcher() -> ScreenWatcher:
    global _watcher
    if _watcher is None:
        _watcher = ScreenWatcher()
    return _watcher


def set_watcher(w: ScreenWatcher | None) -> None:
    global _watcher
    _watcher = w
