"""On-device text recognition with Apple's Vision framework (runs on the Neural Engine).
Works directly on in-memory frames (CVPixelBuffer) or CGImages; nothing touches disk."""

from __future__ import annotations


def recognize(image, accurate: bool = True) -> list[tuple[str, float, float, float, float, float]]:
    """Return (text, x, y, w, h, confidence), coordinates normalised to 0..1 with a
    top-left origin. `image` is a CVPixelBuffer (from a live stream) or a CGImage."""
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
