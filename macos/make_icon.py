"""Draws ONYX's app icon (a glowing orb on a dark squircle) and writes macos/AppIcon.icns."""

import pathlib
import shutil
import subprocess
import tempfile

from AppKit import (NSBezierPath, NSBitmapImageRep, NSColor, NSDeviceRGBColorSpace, NSGradient, NSGraphicsContext,
                    NSMakePoint, NSMakeRect)

HERE = pathlib.Path(__file__).parent


def rgb(r, g, b, a=1.0):
    return NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, a)


def draw(px: int) -> bytes:
    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, px, px, 8, 4, True, False, NSDeviceRGBColorSpace, 0, 0)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
    s = px / 1024
    # Squircle background, like a macOS app icon (824/1024 with margins).
    bg = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(NSMakeRect(100 * s, 100 * s, 824 * s, 824 * s), 185 * s, 185 * s)
    NSGradient.alloc().initWithStartingColor_endingColor_(rgb(0.09, 0.09, 0.12), rgb(0.0, 0.0, 0.0)).drawInBezierPath_angle_(bg, -90)
    # Soft glow behind the orb.
    glow = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(232 * s, 232 * s, 560 * s, 560 * s))
    NSGradient.alloc().initWithColors_([rgb(0.55, 0.4, 1, 0.55), rgb(0.55, 0.4, 1, 0.0)]).drawInBezierPath_relativeCenterPosition_(glow, NSMakePoint(0, 0))
    # The orb: cyan -> violet -> pink.
    orb = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(312 * s, 312 * s, 400 * s, 400 * s))
    NSGradient.alloc().initWithColors_([rgb(0.25, 0.85, 1), rgb(0.55, 0.4, 1), rgb(1, 0.35, 0.75)]).drawInBezierPath_angle_(orb, -35)
    # Highlight.
    hl = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(380 * s, 520 * s, 170 * s, 130 * s))
    NSGradient.alloc().initWithColors_([rgb(1, 1, 1, 0.75), rgb(1, 1, 1, 0.0)]).drawInBezierPath_relativeCenterPosition_(hl, NSMakePoint(-0.2, 0.2))
    NSGraphicsContext.restoreGraphicsState()
    return bytes(rep.representationUsingType_properties_(4, {}))  # PNG


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        iconset = pathlib.Path(tmp) / "AppIcon.iconset"
        iconset.mkdir()
        for size in (16, 32, 128, 256, 512):
            (iconset / f"icon_{size}x{size}.png").write_bytes(draw(size))
            (iconset / f"icon_{size}x{size}@2x.png").write_bytes(draw(size * 2))
        out = HERE / "AppIcon.icns"
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(out)], check=True)
        shutil.copy(iconset / "icon_512x512@2x.png", HERE / "AppIcon.png")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
