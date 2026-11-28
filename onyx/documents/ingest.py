"""Turn an attached file into text a language model can read, entirely on-device.

* PDF: the text layer of each page through PDFKit; pages with no real text (scans,
  photos of paper) are rendered at 2x and read with Apple Vision's text recognition.
* Image: Vision reads all text in reading order, classifies the scene ("dog",
  "beach", "document"), counts faces, spots animals and decodes QR codes/barcodes.
* Documents: plain text, Markdown, code, Word, RTF and HTML through the same
  readers the file tools use.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from onyx.vision.layout import render_rows, to_lines
from onyx.vision.ocr import recognize

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".heic", ".heif", ".tif", ".tiff", ".gif", ".bmp", ".webp"}
RICH_TEXT_EXT = {".docx", ".doc", ".rtf", ".rtfd", ".odt", ".html", ".htm", ".webarchive", ".pages"}
MAX_PAGES = 80
MIN_TEXT_PER_PAGE = 40  # fewer characters than this means "probably a scan"


@dataclass
class Document:
    name: str
    path: str
    kind: str  # pdf | image | text
    pages: list[str]
    ocr_pages: int = 0
    total_pages: int = 0
    labels: list[str] = field(default_factory=list)
    faces: int = 0
    codes: list[str] = field(default_factory=list)
    size: tuple[int, int] = (0, 0)

    @property
    def chars(self) -> int:
        return sum(len(p) for p in self.pages)

    def summary(self) -> str:
        if self.kind == "pdf":
            extra = f", {self.ocr_pages} scanned page{'s' if self.ocr_pages != 1 else ''} read with OCR" if self.ocr_pages else ""
            cut = f", first {len(self.pages)} read" if self.total_pages > len(self.pages) else ""
            return f"{self.name} (PDF, {self.total_pages} page{'s' if self.total_pages != 1 else ''}{extra}{cut})"
        if self.kind == "image":
            bits = []
            if self.labels:
                bits.append("looks like: " + ", ".join(self.labels[:4]))
            if self.faces:
                bits.append(f"{self.faces} face{'s' if self.faces != 1 else ''}")
            words = len(self.pages[0].split()) if self.pages and self.pages[0] else 0
            bits.append(f"{words} words of text" if words else "no text")
            return f"{self.name} (image {self.size[0]}x{self.size[1]}; {'; '.join(bits)})"
        return f"{self.name} (document, {self.chars:,} characters)"


def _load_cgimage(path: str):
    import Quartz
    from Foundation import NSURL

    src = Quartz.CGImageSourceCreateWithURL(NSURL.fileURLWithPath_(path), None)
    if src is None:
        raise ValueError(f"couldn't open the image {Path(path).name}")
    img = Quartz.CGImageSourceCreateImageAtIndex(src, 0, None)
    if img is None:
        raise ValueError(f"couldn't decode the image {Path(path).name}")
    return img


def _ocr_text(cgimage) -> str:
    import Quartz

    w, h = Quartz.CGImageGetWidth(cgimage), Quartz.CGImageGetHeight(cgimage)
    lines = to_lines(recognize(cgimage), float(w), float(h), min_conf=0.35)
    return render_rows(lines, limit=60_000)


def render_pdf_page(path: str, index: int, scale: float = 2.0):
    """Rasterise one PDF page to a CGImage (white background) for OCR."""
    import Quartz
    from Foundation import NSURL

    pdf = Quartz.CGPDFDocumentCreateWithURL(NSURL.fileURLWithPath_(path))
    page = Quartz.CGPDFDocumentGetPage(pdf, index + 1)
    box = Quartz.CGPDFPageGetBoxRect(page, Quartz.kCGPDFMediaBox)
    w, h = int(box.size.width * scale), int(box.size.height * scale)
    ctx = Quartz.CGBitmapContextCreate(None, w, h, 8, 0, Quartz.CGColorSpaceCreateDeviceRGB(),
                                       Quartz.kCGImageAlphaPremultipliedLast)
    Quartz.CGContextSetRGBFillColor(ctx, 1, 1, 1, 1)
    Quartz.CGContextFillRect(ctx, ((0, 0), (w, h)))
    Quartz.CGContextScaleCTM(ctx, scale, scale)
    Quartz.CGContextTranslateCTM(ctx, -box.origin.x, -box.origin.y)
    Quartz.CGContextDrawPDFPage(ctx, page)
    return Quartz.CGBitmapContextCreateImage(ctx)


def _ingest_pdf(path: str, progress=None) -> Document:
    import Quartz
    from Foundation import NSURL

    doc = Quartz.PDFDocument.alloc().initWithURL_(NSURL.fileURLWithPath_(path))
    if doc is None:
        raise ValueError(f"couldn't open the PDF {Path(path).name} (it may be password-protected)")
    total = int(doc.pageCount())
    pages, ocr = [], 0
    for i in range(min(total, MAX_PAGES)):
        text = str(doc.pageAtIndex_(i).string() or "").strip()
        if len(text) < MIN_TEXT_PER_PAGE:
            scanned = _ocr_text(render_pdf_page(path, i))
            if len(scanned) > len(text):
                text, ocr = scanned, ocr + 1
        pages.append(text)
        if progress:
            progress(i + 1, min(total, MAX_PAGES))
    return Document(Path(path).name, path, "pdf", pages, ocr_pages=ocr, total_pages=total)


def _ingest_image(path: str) -> Document:
    import Quartz
    import Vision

    img = _load_cgimage(path)
    size = (int(Quartz.CGImageGetWidth(img)), int(Quartz.CGImageGetHeight(img)))
    text = _ocr_text(img)

    classify = Vision.VNClassifyImageRequest.alloc().init()
    faces = Vision.VNDetectFaceRectanglesRequest.alloc().init()
    animals = Vision.VNRecognizeAnimalsRequest.alloc().init()
    codes = Vision.VNDetectBarcodesRequest.alloc().init()
    handler = Vision.VNImageRequestHandler.alloc().initWithCGImage_options_(img, None)
    handler.performRequests_error_([classify, faces, animals, codes], None)

    labels: list[str] = []
    for a in animals.results() or []:
        for lab in a.labels() or []:
            if lab.confidence() > 0.5:
                labels.append(str(lab.identifier()).lower())
    for obs in sorted(classify.results() or [], key=lambda o: -o.confidence()):
        if obs.confidence() < 0.25 or len(labels) >= 6:
            break
        name = str(obs.identifier()).replace("_", " ")
        if name not in labels:
            labels.append(name)
    payloads = [str(c.payloadStringValue()) for c in (codes.results() or []) if c.payloadStringValue()]
    return Document(Path(path).name, path, "image", [text], total_pages=1, labels=labels,
                    faces=len(faces.results() or []), codes=payloads, size=size)


def _ingest_text(path: str) -> Document:
    p = Path(path)
    if p.suffix.lower() in RICH_TEXT_EXT:
        text = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(p)], capture_output=True, text=True,
                              timeout=30).stdout
    else:
        data = p.read_bytes()[:4_000_000]
        if b"\x00" in data[:4096]:
            raise ValueError(f"{p.name} is a binary file I can't read")
        text = data.decode("utf-8", errors="replace")
    return Document(p.name, path, "text", [text.strip()], total_pages=1)


def ingest(path: str, progress=None) -> Document:
    p = Path(path).expanduser()
    if not p.is_file():
        raise FileNotFoundError(f"There's no file at {p}")
    ext = p.suffix.lower()
    if ext == ".pdf":
        return _ingest_pdf(str(p), progress)
    if ext in IMAGE_EXT:
        return _ingest_image(str(p))
    return _ingest_text(str(p))


def describe_image(doc: Document) -> str:
    """Everything known about an image, as text."""
    parts = [f"Image {doc.name}, {doc.size[0]}x{doc.size[1]} pixels."]
    if doc.labels:
        parts.append("Scene classification (on-device, approximate): " + ", ".join(doc.labels) + ".")
    if doc.faces:
        parts.append(f"Faces detected: {doc.faces}.")
    if doc.codes:
        parts.append("QR/barcode contents: " + " | ".join(doc.codes))
    parts.append("Text in the image (reading order):\n" + (doc.pages[0] if doc.pages and doc.pages[0] else "(none)"))
    return "\n".join(parts)
