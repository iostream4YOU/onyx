"""Turning recognised text boxes + the window list into a description a small
model can reason over: text grouped by the app window it sits in, in reading order."""

from __future__ import annotations

from dataclasses import dataclass

MENU_BAR_PTS = 30
SKIP_OWNERS = {"Window Server", "Dock", "Control Center", "Notification Center", "Spotlight", "WindowManager", "screencaptureui"}


@dataclass
class Line:
    text: str
    x: float  # points, top-left origin
    y: float
    w: float
    h: float
    conf: float


@dataclass
class Window:
    app: str
    title: str
    x: float
    y: float
    w: float
    h: float

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px <= self.x + self.w and self.y <= py <= self.y + self.h

    @property
    def label(self) -> str:
        return self.app + (f' - "{self.title}"' if self.title else "")


def to_lines(raw, width: float, height: float, min_conf: float = 0.3) -> list[Line]:
    """raw: (text, x, y, w, h, conf) normalised 0..1, top-left origin."""
    return [
        Line(t.strip(), x * width, y * height, w * width, h * height, c)
        for t, x, y, w, h, c in raw
        if c >= min_conf and t.strip()
    ]


def group_by_window(lines: list[Line], windows: list[Window]) -> list[tuple[str, list[Line]]]:
    """Assign each line to the frontmost window (windows are front to back) containing its centre."""
    groups: dict[int, list[Line]] = {}
    menu: list[Line] = []
    other: list[Line] = []
    for ln in lines:
        cx, cy = ln.x + ln.w / 2, ln.y + ln.h / 2
        for i, w in enumerate(windows):
            if w.contains(cx, cy):
                groups.setdefault(i, []).append(ln)
                break
        else:
            (menu if cy < MENU_BAR_PTS else other).append(ln)
    out: list[tuple[str, list[Line]]] = []
    for i, w in enumerate(windows):
        if i in groups:
            out.append((w.label + (" (front window)" if i == 0 else ""), groups[i]))
    if other:
        out.append(("Desktop / other", other))
    if menu:
        out.append(("Menu bar", menu))
    return out


def render_rows(lines: list[Line], limit: int) -> str:
    """Reading order: top to bottom, and left to right within a row."""
    rows: list[list[Line]] = []
    for ln in sorted(lines, key=lambda l: (l.y, l.x)):
        if rows and abs(rows[-1][0].y - ln.y) < max(6.0, ln.h * 0.5):
            rows[-1].append(ln)
        else:
            rows.append([ln])
    text = "\n".join("   ".join(l.text for l in sorted(r, key=lambda l: l.x)) for r in rows)
    return text if len(text) <= limit else text[:limit] + " [...]"


def describe(lines: list[Line], windows: list[Window], size: tuple[float, float], scope: str = "all", budget: int = 3800) -> str:
    groups = group_by_window(lines, windows)
    if scope == "front window" and groups:
        groups = groups[:1]
    apps: list[str] = []
    for w in windows:
        if w.app not in apps:
            apps.append(w.app)
    head = f"Screen {size[0]:.0f}x{size[1]:.0f} pt. Visible apps (front first): {', '.join(apps) or 'none'}."
    parts = [head]
    used = len(head)
    for n, (label, ls) in enumerate(groups):
        share = int(budget * 0.6) if n == 0 else max(250, (budget - used) // max(1, len(groups) - n))
        body = render_rows(ls, min(share, max(0, budget - used - len(label) - 10)))
        if not body:
            continue
        block = f"\n== {label} ==\n{body}"
        parts.append(block)
        used += len(block)
        if used >= budget:
            break
    if len(parts) == 1:
        parts.append("\nNo readable text on screen (it may be showing only images or video).")
    return "".join(parts)
