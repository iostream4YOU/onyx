"""Screen brightness of the built-in display, through DisplayServices (the framework the
brightness keys use). One "unit" in "brighter by 2" is one key press: 1/16 of the range."""

from __future__ import annotations

import ctypes

from onyx.safety.journal import undo_handler
from onyx.tools.registry import Risk, ToolOutput, tool

STEPS = 16  # a brightness or volume key press moves 1/16 of the range

_ds = None


def _display_services():
    global _ds
    if _ds is None:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cg.CGMainDisplayID.restype = ctypes.c_uint32
        ds = ctypes.CDLL("/System/Library/PrivateFrameworks/DisplayServices.framework/DisplayServices")
        ds.DisplayServicesGetBrightness.argtypes = [ctypes.c_uint32, ctypes.POINTER(ctypes.c_float)]
        ds.DisplayServicesSetBrightness.argtypes = [ctypes.c_uint32, ctypes.c_float]
        _ds = (ds, cg.CGMainDisplayID())
    return _ds


def brightness() -> int:
    """Current brightness of the built-in display, 0-100."""
    ds, display = _display_services()
    v = ctypes.c_float()
    if ds.DisplayServicesGetBrightness(display, ctypes.byref(v)) != 0:
        raise RuntimeError("I can't read the brightness of this display.")
    return round(v.value * 100)


def _set_brightness(level: int) -> None:
    ds, display = _display_services()
    if ds.DisplayServicesSetBrightness(display, ctypes.c_float(max(0, min(100, level)) / 100)) != 0:
        raise RuntimeError("I can't change the brightness of this display.")


@tool(Risk.CHANGE, hidden=True)
def set_brightness(level: int) -> ToolOutput:
    """Set the screen brightness of the built-in display.

    Args:
        level: Brightness from 0 to 100.
    """
    level = max(0, min(100, level))
    before = brightness()
    _set_brightness(level)
    return ToolOutput(f"Brightness set to {level}%.", undo={"kind": "set_brightness", "level": before},
                      summary=f"Brightness {before}->{level}")


@undo_handler("set_brightness")
def _undo_brightness(r: dict) -> str:
    _set_brightness(int(r["level"]))
    return f"Brightness back to {r['level']}%."
