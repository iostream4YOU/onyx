import time

from onyx.vision.layout import Line, Window, describe, group_by_window, to_lines
from onyx.vision.live import ScreenState, ScreenWatcher
from onyx.vision.ocr import recognize

SIZE = (1710.0, 1112.0)
CODE = Window("Visual Studio Code", "train.py", 0, 30, 1100, 1080)
SLACK = Window("Slack", "#ml-team", 900, 100, 800, 700)  # partly behind VS Code


def line(text, x, y):
    return Line(text, x, y, 10 * len(text), 16, 0.9)


def render(lines: list[str], w: int = 1200, h: int = 400):
    """Draw real text into a CGImage, so OCR is tested without touching the screen."""
    from AppKit import (NSBitmapImageRep, NSColor, NSDeviceRGBColorSpace, NSFont, NSFontAttributeName,
                        NSForegroundColorAttributeName, NSGraphicsContext, NSMakeRect, NSRectFill, NSString)

    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, w, h, 8, 4, True, False, NSDeviceRGBColorSpace, 0, 0)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
    NSColor.whiteColor().set()
    NSRectFill(NSMakeRect(0, 0, w, h))
    attrs = {NSFontAttributeName: NSFont.systemFontOfSize_(30), NSForegroundColorAttributeName: NSColor.blackColor()}
    for i, t in enumerate(lines):
        NSString.stringWithString_(t).drawAtPoint_withAttributes_((30, h - 70 - i * 70), attrs)
    NSGraphicsContext.restoreGraphicsState()
    import Quartz

    png = rep.representationUsingType_properties_(4, {})  # NSBitmapImageFileTypePNG
    src = Quartz.CGImageSourceCreateWithData(png, None)
    return Quartz.CGImageSourceCreateImageAtIndex(src, 0, None)


def test_ocr_reads_rendered_text_in_reading_order():
    img = render(["ModuleNotFoundError: No module named pandas", "Priya: push the eval numbers before standup"])
    raw = recognize(img)
    texts = [t for t, *_ in sorted(raw, key=lambda r: r[2])]  # by y, top first
    joined = " ".join(texts).lower()
    assert "modulenotfounderror" in joined and "pandas" in joined and "standup" in joined
    assert "module" in texts[0].lower()  # top line first
    assert all(0 <= v <= 1 for r in raw for v in r[1:5])


def test_lines_are_assigned_to_the_frontmost_window_containing_them():
    lines = [line("import pandas", 50, 200), line("Priya: standup at 11", 1200, 300), line("Wi-Fi", 1500, 5)]
    groups = dict(group_by_window(lines, [CODE, SLACK]))
    assert [l.text for l in groups['Visual Studio Code - "train.py" (front window)']] == ["import pandas"]
    assert [l.text for l in groups['Slack - "#ml-team"']] == ["Priya: standup at 11"]
    assert [l.text for l in groups["Menu bar"]] == ["Wi-Fi"]


def test_describe_and_budget():
    lines = [line(f"row {i} " + "x" * 40, 50, 40 + i * 20) for i in range(300)]
    out = describe(lines, [CODE], SIZE, budget=1500)
    assert out.startswith("Screen 1710x1112 pt. Visible apps (front first): Visual Studio Code.")
    assert len(out) < 1700 and "row 0" in out


def test_to_lines_drops_low_confidence_and_scales():
    raw = [("hello", 0.5, 0.5, 0.1, 0.02, 0.95), ("noise", 0.1, 0.1, 0.1, 0.1, 0.1)]
    out = to_lines(raw, *SIZE)
    assert [l.text for l in out] == ["hello"] and abs(out[0].x - 855) < 1e-6


def test_watcher_timeline_and_privacy():
    w = ScreenWatcher()
    t = time.time()
    w.update(ScreenState(t, "Safari", [Window("Safari", "Docs", 0, 0, 1710, 1112)], [line("Getting started guide", 50, 100)], SIZE, 10))
    w.update(ScreenState(t + 2, "Visual Studio Code", [CODE], [
        line("Traceback (most recent call last):", 50, 400),
        line("ModuleNotFoundError: No module named 'pandas'", 50, 420),
        line("$ python train.py", 50, 380),
    ], SIZE, 10))
    tl = w.timeline(5)
    assert "Looking at Safari" in tl and 'Looking at Visual Studio Code - "train.py"' in tl
    assert "ModuleNotFoundError" in tl
    now = w.describe_now()
    assert "pandas" in now and "live view" in now

    # A password manager opened on top: its text is dropped and never described.
    pw = Window("1Password", "Vault", 300, 200, 600, 400)
    w.update(ScreenState(t + 4, "1Password", [pw, CODE], [line("hunter2-secret-password", 400, 300)], SIZE, 10))
    assert "hunter2" not in w.describe_now() and "hunter2" not in w.timeline(5)


def test_describe_before_first_frame():
    assert "still reading" in ScreenWatcher().describe_now()
