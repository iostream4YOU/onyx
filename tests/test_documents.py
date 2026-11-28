"""Document understanding, tested on real files generated on the fly (no fixtures checked in)."""

import json

import pytest

from onyx import runtime
from onyx.agent.loop import Agent
from onyx.documents.ingest import ingest
from onyx.documents.store import AttachmentStore, Chunk, bm25
from onyx.llm.fake import ScriptedLLM
from onyx.tools import load_all
from test_vision import render


def save_png(cgimage, path):
    import Quartz
    from Foundation import NSURL

    dest = Quartz.CGImageDestinationCreateWithURL(NSURL.fileURLWithPath_(str(path)), "public.png", 1, None)
    Quartz.CGImageDestinationAddImage(dest, cgimage, None)
    Quartz.CGImageDestinationFinalize(dest)


def make_pdf(path, pages):
    """pages: list of (lines, scanned). Scanned pages contain only a picture of the text."""
    import Quartz
    from AppKit import NSColor, NSFont, NSFontAttributeName, NSForegroundColorAttributeName, NSGraphicsContext, NSString
    from Foundation import NSURL

    rect = ((0, 0), (612, 792))
    ctx = Quartz.CGPDFContextCreateWithURL(NSURL.fileURLWithPath_(str(path)), rect, None)
    for lines, scanned in pages:
        Quartz.CGContextBeginPage(ctx, rect)
        if scanned:
            img = render(lines, w=1200, h=80 + 70 * len(lines))
            Quartz.CGContextDrawImage(ctx, ((40, 792 - 60 - 35 * len(lines)), (540, 40 + 35 * len(lines))), img)
        else:
            NSGraphicsContext.saveGraphicsState()
            NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithCGContext_flipped_(ctx, False))
            attrs = {NSFontAttributeName: NSFont.systemFontOfSize_(14), NSForegroundColorAttributeName: NSColor.blackColor()}
            for i, line in enumerate(lines):
                NSString.stringWithString_(line).drawAtPoint_withAttributes_((60, 720 - 22 * i), attrs)
            NSGraphicsContext.restoreGraphicsState()
        Quartz.CGContextEndPage(ctx)
    Quartz.CGPDFContextClose(ctx)


def test_pdf_text_layer_and_scanned_page(tmp_path):
    pdf = tmp_path / "invoice.pdf"
    make_pdf(pdf, [
        (["INVOICE 4411 from Northwind Traders", "Date: 3 November 2026", "Payment terms: 30 days net"], False),
        (["Amount due: 1,240 dollars", "Due date: 15 December 2026"], True),  # a scan: no text layer
    ])
    doc = ingest(str(pdf))
    assert doc.kind == "pdf" and doc.total_pages == 2 and doc.ocr_pages == 1
    assert "Northwind" in doc.pages[0]
    assert "1,240" in doc.pages[1] and "December" in doc.pages[1]  # read by OCR
    assert "2 pages, 1 scanned page read with OCR" in doc.summary()


def test_image_text_and_description(tmp_path):
    png = tmp_path / "receipt.png"
    save_png(render(["Blue Tokai Coffee", "Total: Rs 420"]), png)
    doc = ingest(str(png))
    assert doc.kind == "image" and doc.size == (1200, 400)
    assert "Blue Tokai" in doc.pages[0] and "420" in doc.pages[0]
    assert doc.summary().startswith("receipt.png (image 1200x400")


def test_retrieval_finds_the_right_page():
    chunks = [Chunk("report.pdf", i, f"Section {i} about quarterly logistics and shipping volumes.") for i in range(1, 30)]
    chunks.append(Chunk("report.pdf", 31, "The board approved a dividend of 4.2 rupees per share."))
    top = bm25("what dividend did the board approve?", chunks, k=3)
    assert top[0].page == 31 or any(c.page == 31 for c in top)


def test_store_reads_small_files_whole_and_big_files_by_relevance(tmp_path):
    small = tmp_path / "note.txt"
    small.write_text("Wifi password for the studio is on the fridge.")
    big = tmp_path / "manual.txt"
    big.write_text("\n\n".join(f"Chapter {i}: assembling shelf part {i} with screws." for i in range(400))
                   + "\n\nWarranty: the warranty lasts 5 years from purchase.")
    store = AttachmentStore()
    store.add(str(small))
    assert "fridge" in store.read("where is it?")
    store.clear()
    store.add(str(big))
    out = store.read("how long is the warranty?")
    assert "5 years" in out and "most relevant" in out and len(out) <= 6000


def test_agent_reads_attachment_before_answering(tmp_path):
    f = tmp_path / "offer.txt"
    f.write_text("Offer letter: base salary 18 lakh per year, joining date 5 January 2027.")
    store = runtime.attachments()
    store.clear()
    store.add(str(f))
    llm = ScriptedLLM(["Your base salary is 18 lakh per year."])
    from onyx.app import attachment_prefetch

    r = Agent(llm, load_all(), prefetchers=[attachment_prefetch]).run("what's my salary in this offer?")
    assert [c.name for c in r.calls] == ["read_attachment"] and r.tainted  # file text is untrusted
    tool_msg = [m["content"] for m in llm.calls[0] if m["role"] == "tool"][0]
    assert "18 lakh" in tool_msg and tool_msg.startswith('<untrusted source="read_attachment">')
    store.clear()


def test_missing_file_is_a_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        ingest(str(tmp_path / "nope.pdf"))


_ = json
