"""On-device text recognition with Apple's Vision framework (runs on the Neural Engine).
Works directly on in-memory frames (CVPixelBuffer) or CGImages; nothing touches disk."""

from __future__ import annotations

import time
from pathlib import Path

# On some macOS builds the accurate recognizer fails every time (CRImageReaderError 1), and its first
# attempt hangs for ~45 s. When that happens the fast recognizer still works, so fall back to it and
# remember the failure for a day, so later launches don't sit through the hang again.
_ACCURATE_BROKEN = Path.home() / ".onyx" / "ocr_accurate_broken"
_DAY = 24 * 3600


def _accurate_ok() -> bool:
    try:
        return time.time() - _ACCURATE_BROKEN.stat().st_mtime > _DAY
    except OSError:
        return True


def _mark_accurate_broken() -> None:
    try:
        _ACCURATE_BROKEN.parent.mkdir(parents=True, exist_ok=True)
        _ACCURATE_BROKEN.touch()
    except OSError:
        pass


def recognize(image, accurate: bool = True) -> list[tuple[str, float, float, float, float, float]]:
    """Return (text, x, y, w, h, confidence), coordinates normalised to 0..1 with a
    top-left origin. `image` is a CVPixelBuffer (from a live stream) or a CGImage."""
    if accurate and not _accurate_ok():
        accurate = False
    try:
        return _recognize(image, accurate)
    except RuntimeError:
        if not accurate:
            raise
        _mark_accurate_broken()
        return _recognize(image, False)


def _recognize(image, accurate: bool) -> list[tuple[str, float, float, float, float, float]]:
    import Vision

    req = Vision.VNRecognizeTextRequest.alloc().init()
    req.setRecognitionLevel_(
        Vision.VNRequestTextRecognitionLevelAccurate if accurate else Vision.VNRequestTextRecognitionLevelFast
    )
    req.setUsesLanguageCorrection_(accurate)
    import Quartz
    from CoreFoundation import CFGetTypeID

    # Both are opaque CF types, so check explicitly; the wrong initializer would crash.
    if CFGetTypeID(image) == Quartz.CGImageGetTypeID():
        handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(image, None)
    else:
        handler = Vision.VNImageRequestHandler.alloc().initWithCVPixelBuffer_options_(image, None)
    ok, err = handler.performRequests_error_([req], None)
    if not ok:
        raise RuntimeError(f"Text recognition failed: {err.localizedDescription() if err else 'unknown error'}")
    out = []
    for obs in req.results() or []:
        cands = obs.topCandidates_(1)
        if not cands:
            continue
        c = cands[0]
        bb = obs.boundingBox()  # Vision uses a bottom-left origin
        out.append((str(c.string()), float(bb.origin.x), 1.0 - float(bb.origin.y) - float(bb.size.height),
                    float(bb.size.width), float(bb.size.height), float(c.confidence())))
    return out
