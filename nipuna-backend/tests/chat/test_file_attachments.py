"""Tests for file attachment extraction, endpoint handling, and pipeline routing."""

from __future__ import annotations

import io
import uuid

import pytest
from docx import Document
from httpx import ASGITransport, AsyncClient
from openpyxl import Workbook

from app.main import app
from app.models.organization import Organization
from app.models.user import User
from app.routers.chat import require_chat_permission
from app.dependencies import get_current_org
from app.services.ai.file_extractor import FileExtractionError, extract_file_for_chat


def _make_minimal_pdf(text: str) -> bytes:
    """Build a minimal valid 1-page uncompressed PDF containing ``text``."""
    safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT\n/F1 12 Tf\n72 720 Td\n({safe}) Tj\nET\n".encode("latin-1")
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        (
            f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("latin-1")
            + stream
            + b"\nendstream\nendobj\n"
        ),
    ]
    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(objects) + 1}\n".encode("latin-1"))
    buf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("latin-1"))
    buf.write(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "latin-1"
        )
    )
    return buf.getvalue()


def _make_xlsx_bytes() -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Revenue"
    ws.append(["Region", "Orders", "Revenue"])
    ws.append(["West", 12, 45000])
    ws.append(["North", 8, 30000])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _make_docx_bytes() -> bytes:
    doc = Document()
    doc.add_heading("Vendor Contract Summary", level=1)
    doc.add_paragraph("Annual retainer fee is INR 240,000 billed quarterly.")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Deliverable"
    table.cell(0, 1).text = "SLA"
    table.cell(1, 0).text = "Tax Filing"
    table.cell(1, 1).text = "5 business days"
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def test_extract_csv_computes_numeric_stats_and_table():
    csv_bytes = b"Account,Amount,Status\nAcme,$1200.50,Paid\nBeta,$800.00,Open\n"
    out = extract_file_for_chat(csv_bytes, "invoices.csv", "text/csv")
    assert out.file_type == "CSV"
    assert "2 data row(s)" in out.summary
    assert "sum=2,000.50" in out.content
    assert "| Acme | $1200.50 | Paid |" in out.content


def test_extract_xlsx_reads_sheets_and_values():
    out = extract_file_for_chat(_make_xlsx_bytes(), "q3_sales.xlsx")
    assert out.file_type == "Excel (.xlsx)"
    assert "1 sheet(s), 2 data row(s)" in out.summary
    assert "### Sheet: Revenue" in out.content
    assert "sum=75,000" in out.content
    assert "| West | 12 | 45000 |" in out.content


def test_extract_docx_reads_paragraphs_and_tables():
    out = extract_file_for_chat(_make_docx_bytes(), "contract.docx")
    assert out.file_type == "Word (.docx)"
    assert "Vendor Contract Summary" in out.content
    assert "Annual retainer fee is INR 240,000" in out.content
    assert "| Deliverable | SLA |" in out.content


def test_extract_pdf_reads_text():
    pdf_bytes = _make_minimal_pdf("Invoice INV-908 Total INR 84,500 Due 2026-08-15")
    out = extract_file_for_chat(pdf_bytes, "invoice_908.pdf", "application/pdf")
    assert out.file_type == "PDF"
    assert "1 page(s)" in out.summary
    assert "INV-908" in out.content
    assert "84,500" in out.content


def test_extract_rejects_unsupported_binary():
    with pytest.raises(FileExtractionError):
        extract_file_for_chat(b"MZ\x90\x00\x03\x00\x00\x00", "setup.exe", "application/x-msdownload")


def _make_png_bytes(width: int = 32, height: int = 24) -> bytes:
    from PIL import Image

    img = Image.new("RGB", (width, height), color=(237, 79, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_pptx_bytes() -> bytes:
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "ppt/slides/slide1.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                "<p:cSld><p:spTree><p:sp><p:txBody>"
                "<a:p><a:r><a:t>Q4 Revenue Deck</a:t></a:r></a:p>"
                "<a:p><a:r><a:t>ARR grew 42% YoY</a:t></a:r></a:p>"
                "</p:txBody></p:sp></p:spTree></p:cSld></p:sld>"
            ),
        )
        zf.writestr(
            "ppt/notesSlides/notesSlide1.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<p:notes xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                "<p:cSld><p:spTree><p:sp><p:txBody>"
                "<a:p><a:r><a:t>Emphasize enterprise retention.</a:t></a:r></a:p>"
                "</p:txBody></p:sp></p:spTree></p:cSld></p:notes>"
            ),
        )
    return buf.getvalue()


def _make_ods_bytes() -> bytes:
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "content.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<office:document-content '
                'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
                'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
                'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
                "<office:body><office:spreadsheet>"
                '<table:table table:name="Expenses">'
                "<table:table-row><table:table-cell><text:p>Item</text:p></table:table-cell>"
                "<table:table-cell><text:p>Cost</text:p></table:table-cell></table:table-row>"
                "<table:table-row><table:table-cell><text:p>Cloud</text:p></table:table-cell>"
                "<table:table-cell><text:p>1200</text:p></table:table-cell></table:table-row>"
                "<table:table-row><table:table-cell><text:p>DNS</text:p></table:table-cell>"
                "<table:table-cell><text:p>300</text:p></table:table-cell></table:table-row>"
                "</table:table></office:spreadsheet></office:body></office:document-content>"
            ),
        )
    return buf.getvalue()


def test_extract_pptx_reads_slides_and_notes():
    out = extract_file_for_chat(_make_pptx_bytes(), "deck.pptx")
    assert out.file_type == "PowerPoint (.pptx)"
    assert "1 slide(s)" in out.summary
    assert "Q4 Revenue Deck" in out.content
    assert "ARR grew 42% YoY" in out.content
    assert "Emphasize enterprise retention." in out.content


def test_extract_ods_reads_sheet_and_stats():
    out = extract_file_for_chat(_make_ods_bytes(), "budget.ods")
    assert out.file_type == "OpenDocument Spreadsheet (.ods)"
    assert "### Sheet: Expenses" in out.content
    assert "sum=1,500" in out.content


def test_extract_rtf_and_eml_and_svg():
    rtf = rb"{\rtf1\ansi {\fonttbl\f0 Arial;} Hello \b World\b0\par Line 2}"
    out_rtf = extract_file_for_chat(rtf, "memo.rtf", "application/rtf")
    assert out_rtf.file_type == "Rich Text (.rtf)"
    assert "Hello" in out_rtf.content
    assert "Line 2" in out_rtf.content

    eml = (
        b"From: alice@example.com\r\n"
        b"To: bob@example.com\r\n"
        b"Subject: GST Filing Update\r\n"
        b"Content-Type: text/plain; charset=utf-8\r\n\r\n"
        b"Please review the Q3 GST return.\r\n"
    )
    out_eml = extract_file_for_chat(eml, "update.eml", "message/rfc822")
    assert out_eml.file_type == "Email (.eml)"
    assert "GST Filing Update" in out_eml.content
    assert "Please review the Q3 GST return." in out_eml.content

    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><text>Chart</text></svg>'
    out_svg = extract_file_for_chat(svg, "diagram.svg", "image/svg+xml")
    assert "<svg" in out_svg.content


@pytest.mark.asyncio
async def test_extract_image_async_with_vision_and_fallback(monkeypatch):
    from app.services.ai import media_extractor
    from app.services.ai.file_extractor import extract_file_for_chat_async

    png = _make_png_bytes(64, 48)

    async def fake_vision(image_bytes, mime_type, prompt=""):
        return "Invoice #402 | Total: $1,250.00", "OpenAI Vision"

    monkeypatch.setattr(media_extractor, "_describe_image_with_vision", fake_vision)
    out = await extract_file_for_chat_async(png, "receipt.png", "image/png")
    assert out.file_type == "Image (PNG)"
    assert "64×48" in out.summary
    assert "Invoice #402" in out.content

    async def no_vision(image_bytes, mime_type, prompt=""):
        return None, None

    monkeypatch.setattr(media_extractor, "_describe_image_with_vision", no_vision)
    monkeypatch.setattr(media_extractor, "_run_tesseract_ocr", lambda _b: "")
    out_meta = await extract_file_for_chat_async(png, "photo.png", "image/png")
    assert out_meta.file_type == "Image (PNG)"
    assert "64×48" in out_meta.content


@pytest.mark.asyncio
async def test_extract_endpoint_parses_xlsx_and_png_and_rejects_exe(monkeypatch):
    from app.services.ai import media_extractor

    async def fake_vision(image_bytes, mime_type, prompt=""):
        return "Screenshot metric: 99.9% uptime", "OpenAI Vision"

    monkeypatch.setattr(media_extractor, "_describe_image_with_vision", fake_vision)

    org = Organization(
        id=uuid.uuid4(),
        name="Test Org",
        plan="pro",
        ai_credits=10,
        clerk_org_id=f"org_{uuid.uuid4().hex[:8]}",
    )
    user = User(
        id=uuid.uuid4(),
        clerk_user_id=f"user_{uuid.uuid4().hex[:8]}",
        email="owner@test.local",
        active_org_id=org.id,
    )

    app.dependency_overrides[get_current_org] = lambda: org
    app.dependency_overrides[require_chat_permission] = lambda: user
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            ok_res = await ac.post(
                "/api/v1/chat/attachments/extract",
                files={
                    "file": (
                        "q3_sales.xlsx",
                        _make_xlsx_bytes(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )
            assert ok_res.status_code == 200, ok_res.text
            body = ok_res.json()
            assert body["filename"] == "q3_sales.xlsx"
            assert body["file_type"] == "Excel (.xlsx)"
            assert "sum=75,000" in body["content"]
            assert "=== FILE: q3_sales.xlsx" in body["formatted_content"]

            img_res = await ac.post(
                "/api/v1/chat/attachments/extract",
                files={"file": ("shot.png", _make_png_bytes(), "image/png")},
            )
            assert img_res.status_code == 200, img_res.text
            assert "99.9% uptime" in img_res.json()["content"]

            bad_res = await ac.post(
                "/api/v1/chat/attachments/extract",
                files={"file": ("malware.exe", b"MZ\x90\x00", "application/x-msdownload")},
            )
            assert bad_res.status_code == 422
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_node_route_does_not_clarify_when_attachments_present():
    from langchain_core.messages import HumanMessage
    from app.services.ai.langgraph_pipeline import (
        _build_system_prompt_for_state,
        node_route,
    )

    state = {
        "messages": [HumanMessage(content="analyze")],
        "org": None,
        "agent": None,
        "db": None,
        "conversation_id": "conv-1",
        "rag_chunks": [],
        "query_datasources": True,
        "attachments": ["=== FILE: report.csv ===\nCol1,Col2\nA,10"],
    }
    out = await node_route(state, config={})
    assert out["route"] != "clarify_first"
    assert out["route"] == "direct_answer"

    prompt = _build_system_prompt_for_state(
        agent_name="Nipuna",
        org_name="Acme",
        domain="Finance",
        objective="Analyze files",
        tools=[],
        tool_evidence={},
        rag_chunks=[],
        attachments=state["attachments"],
        user_message="analyze",
    )
    assert "ATTACHED FILES PRESENT" in prompt
    assert "=== FILE: report.csv ===" in prompt
