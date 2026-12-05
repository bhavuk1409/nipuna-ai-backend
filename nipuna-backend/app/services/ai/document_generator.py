"""Professional PDF, Word (.docx), and Markdown report generator for AI chat."""

from __future__ import annotations

import hashlib
import hmac
import io
import logging
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

GENERATED_DOCS_DIR = Path(os.getenv("NIPUNA_GENERATED_DOCS_DIR", "/tmp/nipuna_generated_docs"))
_DOC_TTL_SECONDS = 86_400  # 24 hours

CREATE_DOCUMENT_TOOLS: list[dict[str, Any]] = [
    {
        "name": "create_document",
        "description": (
            "Generate a professionally formatted downloadable PDF, Word (.docx), or Markdown (.md) "
            "document or executive report from structured Markdown content, and return a download link "
            "for the user in chat. Use this whenever the user asks to create, generate, export, or "
            "download a report, PDF, Word doc, summary document, proposal, or memo."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "title": {
                    "type": "string",
                    "description": "Document or report title (e.g. 'Q3 Financial & Cashflow Report')",
                },
                "content": {
                    "type": "string",
                    "description": (
                        "Full report body in clean Markdown (use ## headings, bullet points, "
                        "**bold** key figures, and | Markdown | tables |)."
                    ),
                },
                "format": {
                    "type": "string",
                    "enum": ["pdf", "docx", "md"],
                    "description": "Output file format: 'pdf' (default), 'docx' (Word), or 'md' (Markdown).",
                },
                "subtitle": {
                    "type": "string",
                    "description": "Optional subtitle or reporting period (e.g. 'FY 2026-27 · Prepared for Leadership')",
                },
                "author": {
                    "type": "string",
                    "description": "Optional author or organization name (defaults to workspace/agent name).",
                },
            },
            "required": ["title", "content"],
        },
        "provider": "DOCGEN",
        "action": "CREATE_DOCUMENT",
    }
]


def _signing_secret() -> bytes:
    settings = get_settings()
    raw = settings.encryption_key or settings.clerk_secret_key or "nipuna-local-doc-signing-key"
    return raw.encode("utf-8")


def sign_doc_token(doc_id: str, filename: str, exp: int) -> str:
    msg = f"{doc_id}:{filename}:{exp}".encode("utf-8")
    return hmac.new(_signing_secret(), msg, hashlib.sha256).hexdigest()


def verify_doc_token(doc_id: str, filename: str, token: str, exp: int) -> bool:
    if exp < int(time.time()):
        return False
    expected = sign_doc_token(doc_id, filename, exp)
    return hmac.compare_digest(expected, token or "")


def _safe_filename(title: str, ext: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", (title or "report").strip()).strip("-").lower()
    slug = slug[:60] or "report"
    return f"{slug}.{ext}"


def _latin1_safe(text: str) -> str:
    """Normalize common Unicode punctuation/currency for built-in PDF core fonts."""
    replacements = {
        "\u2014": "--",
        "\u2013": "-",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2022": "-",
        "\u2026": "...",
        "\u20b9": "INR ",
        "\u20ac": "EUR ",
        "\u00a3": "GBP ",
        "\u00d7": "x",
        "\u2192": "->",
        "\u2265": ">=",
        "\u2264": "<=",
        "\u00a0": " ",
    }
    for k, v in replacements.items():
        text = text.replace(k, v)
    return text.encode("latin-1", errors="replace").decode("latin-1")


def _strip_md_inline(text: str) -> str:
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"__(.+?)__", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 (\2)", text)
    return text


def _parse_markdown_blocks(content: str) -> list[dict[str, Any]]:
    """Parse Markdown into headings, paragraphs, bullets, blockquotes, rules, and tables."""
    lines = (content or "").replace("\r\n", "\n").split("\n")
    blocks: list[dict[str, Any]] = []
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i].rstrip()
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        if re.fullmatch(r"[-*_]{3,}", stripped):
            blocks.append({"type": "hr"})
            i += 1
            continue

        # Heading
        h_match = re.match(r"^(#{1,3})\s+(.+)$", stripped)
        if h_match:
            blocks.append({
                "type": "heading",
                "level": len(h_match.group(1)),
                "text": h_match.group(2).strip(),
            })
            i += 1
            continue

        # Markdown table
        if "|" in stripped and i + 1 < n and re.match(r"^\|?\s*[-:| ]+\s*\|?$", lines[i + 1].strip()):
            table_rows: list[list[str]] = []
            while i < n and "|" in lines[i].strip():
                row_line = lines[i].strip().strip("|")
                cells = [c.strip() for c in row_line.split("|")]
                # Skip separator row
                if not all(re.fullmatch(r":?-+:?", c.replace(" ", "")) for c in cells if c):
                    table_rows.append(cells)
                i += 1
            if table_rows:
                blocks.append({"type": "table", "rows": table_rows})
            continue

        # Blockquote
        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                quote_lines.append(lines[i].strip().lstrip(">").strip())
                i += 1
            blocks.append({"type": "quote", "text": " ".join(quote_lines)})
            continue

        # Bullet / numbered list item
        list_match = re.match(r"^(?:[-*+]|\d+\.)\s+(.+)$", stripped)
        if list_match:
            items: list[str] = []
            while i < n:
                m = re.match(r"^(?:[-*+]|\d+\.)\s+(.+)$", lines[i].strip())
                if not m:
                    break
                items.append(m.group(1).strip())
                i += 1
            blocks.append({"type": "list", "items": items})
            continue

        # Paragraph
        para_lines: list[str] = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or nxt.startswith("#")
                or nxt.startswith(">")
                or re.match(r"^(?:[-*+]|\d+\.)\s+", nxt)
                or re.fullmatch(r"[-*_]{3,}", nxt)
                or "|" in nxt
            ):
                break
            para_lines.append(nxt)
            i += 1
        blocks.append({"type": "paragraph", "text": " ".join(para_lines)})

    return blocks


def render_pdf_bytes(title: str, content: str, subtitle: str = "", author: str = "") -> bytes:
    """Render an executive-styled PDF report using fpdf2."""
    from fpdf import FPDF

    date_str = datetime.now(timezone.utc).strftime("%B %d, %Y")
    author_line = _latin1_safe(author or "Nipuna AI")
    safe_title = _latin1_safe(title or "Executive Report")
    safe_sub = _latin1_safe(subtitle)

    class _ReportPDF(FPDF):
        def footer(self) -> None:
            self.set_y(-13)
            self.set_font("Helvetica", size=8)
            self.set_text_color(130, 126, 122)
            self.cell(0, 8, f"{author_line}  |  Generated {date_str}  |  Page {self.page_no()}/{{nb}}", align="C")

    pdf = _ReportPDF(orientation="P", unit="mm", format="A4")
    pdf.alias_nb_pages()
    pdf.set_auto_page_break(auto=True, margin=18)
    pdf.set_margins(16, 16, 16)
    pdf.add_page()

    # Header banner
    pdf.set_fill_color(23, 23, 23)
    pdf.rect(0, 0, 210, 34, style="F")
    pdf.set_fill_color(237, 79, 0)
    pdf.rect(0, 34, 210, 1.5, style="F")

    pdf.set_xy(16, 8)
    pdf.set_font("Helvetica", style="B", size=17)
    pdf.set_text_color(255, 255, 255)
    pdf.multi_cell(178, 7, safe_title)

    meta_parts = [p for p in (safe_sub, f"{author_line}  |  {date_str}") if p]
    pdf.set_x(16)
    pdf.set_font("Helvetica", size=9)
    pdf.set_text_color(200, 196, 192)
    pdf.cell(178, 5, "  |  ".join(meta_parts)[:110])

    pdf.set_y(42)

    blocks = _parse_markdown_blocks(content)
    for blk in blocks:
        btype = blk["type"]
        if btype == "hr":
            y = pdf.get_y() + 2
            pdf.set_draw_color(210, 206, 202)
            pdf.line(16, y, 194, y)
            pdf.set_y(y + 4)
        elif btype == "heading":
            lvl = blk["level"]
            pdf.ln(3 if lvl == 1 else 2)
            pdf.set_font("Helvetica", style="B", size={1: 14, 2: 12, 3: 10.5}.get(lvl, 11))
            pdf.set_text_color(237, 79, 0) if lvl == 2 else pdf.set_text_color(23, 23, 23)
            pdf.multi_cell(0, 6.5, _latin1_safe(_strip_md_inline(blk["text"])))
            pdf.ln(1)
        elif btype == "quote":
            pdf.set_fill_color(246, 244, 242)
            pdf.set_draw_color(237, 79, 0)
            y_start = pdf.get_y()
            pdf.set_x(20)
            pdf.set_font("Helvetica", style="I", size=10)
            pdf.set_text_color(70, 68, 66)
            pdf.multi_cell(172, 5.5, _latin1_safe(_strip_md_inline(blk["text"])), fill=True)
            y_end = pdf.get_y()
            pdf.line(18, y_start, 18, y_end)
            pdf.ln(2)
        elif btype == "list":
            pdf.set_font("Helvetica", size=10)
            pdf.set_text_color(38, 38, 38)
            for item in blk["items"]:
                pdf.set_x(18)
                pdf.multi_cell(174, 5.5, _latin1_safe(f"-  {_strip_md_inline(item)}"))
            pdf.ln(2)
        elif btype == "table":
            rows = blk["rows"]
            col_count = max(len(r) for r in rows)
            if col_count == 0:
                continue
            col_w = 178.0 / col_count
            for r_idx, row in enumerate(rows):
                if pdf.get_y() > 265:
                    pdf.add_page()
                is_header = r_idx == 0
                pdf.set_font("Helvetica", style="B" if is_header else "", size=8.8)
                if is_header:
                    pdf.set_fill_color(32, 32, 32)
                    pdf.set_text_color(255, 255, 255)
                elif r_idx % 2 == 1:
                    pdf.set_fill_color(247, 246, 244)
                    pdf.set_text_color(38, 38, 38)
                else:
                    pdf.set_fill_color(255, 255, 255)
                    pdf.set_text_color(38, 38, 38)
                pdf.set_draw_color(218, 214, 210)
                for c_idx in range(col_count):
                    val = row[c_idx] if c_idx < len(row) else ""
                    txt = _latin1_safe(_strip_md_inline(val))[:48]
                    pdf.cell(col_w, 6.5, f" {txt}", border=1, fill=True)
                pdf.ln()
            pdf.ln(3)
        else:
            pdf.set_font("Helvetica", size=10)
            pdf.set_text_color(38, 38, 38)
            pdf.multi_cell(0, 5.5, _latin1_safe(_strip_md_inline(blk["text"])))
            pdf.ln(2)

    raw_out = pdf.output()
    return bytes(raw_out) if isinstance(raw_out, (bytes, bytearray)) else raw_out.encode("latin-1")


def render_docx_bytes(title: str, content: str, subtitle: str = "", author: str = "") -> bytes:
    """Render an executive-styled Word (.docx) document using python-docx."""
    from docx import Document
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls
    from docx.shared import Inches, Pt, RGBColor

    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(0.8)
        section.bottom_margin = Inches(0.8)
        section.left_margin = Inches(0.85)
        section.right_margin = Inches(0.85)

    title_p = doc.add_paragraph()
    title_run = title_p.add_run(title or "Executive Report")
    title_run.bold = True
    title_run.font.size = Pt(22)
    title_run.font.color.rgb = RGBColor(23, 23, 23)

    date_str = datetime.now(timezone.utc).strftime("%B %d, %Y")
    meta_parts = [p for p in (subtitle, author or "Nipuna AI", date_str) if p]
    meta_p = doc.add_paragraph()
    meta_run = meta_p.add_run("  |  ".join(meta_parts))
    meta_run.font.size = Pt(9.5)
    meta_run.font.color.rgb = RGBColor(110, 106, 102)

    blocks = _parse_markdown_blocks(content)
    for blk in blocks:
        btype = blk["type"]
        if btype == "hr":
            doc.add_paragraph("_" * 60)
        elif btype == "heading":
            h = doc.add_heading(_strip_md_inline(blk["text"]), level=min(blk["level"], 3))
            if blk["level"] == 2 and h.runs:
                h.runs[0].font.color.rgb = RGBColor(237, 79, 0)
        elif btype == "quote":
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Inches(0.25)
            r = p.add_run(_strip_md_inline(blk["text"]))
            r.italic = True
            r.font.color.rgb = RGBColor(80, 78, 76)
        elif btype == "list":
            for item in blk["items"]:
                doc.add_paragraph(_strip_md_inline(item), style="List Bullet")
        elif btype == "table":
            rows = blk["rows"]
            col_count = max(len(r) for r in rows)
            if col_count == 0:
                continue
            tbl = doc.add_table(rows=len(rows), cols=col_count)
            tbl.style = "Table Grid"
            for r_idx, row in enumerate(rows):
                for c_idx in range(col_count):
                    cell = tbl.cell(r_idx, c_idx)
                    cell.text = _strip_md_inline(row[c_idx] if c_idx < len(row) else "")
                    if r_idx == 0:
                        shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="202020"/>')
                        cell._tc.get_or_add_tcPr().append(shading)
                        for p in cell.paragraphs:
                            for run in p.runs:
                                run.bold = True
                                run.font.color.rgb = RGBColor(255, 255, 255)
        else:
            doc.add_paragraph(_strip_md_inline(blk["text"]))

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _cleanup_expired_docs() -> None:
    if not GENERATED_DOCS_DIR.exists():
        return
    cutoff = time.time() - _DOC_TTL_SECONDS
    try:
        for entry in GENERATED_DOCS_DIR.iterdir():
            if entry.is_dir() and entry.stat().st_mtime < cutoff:
                for child in entry.iterdir():
                    child.unlink(missing_ok=True)
                entry.rmdir()
    except Exception:
        pass


def create_document_artifact(
    *,
    title: str,
    content: str,
    fmt: str = "pdf",
    subtitle: str = "",
    author: str = "",
) -> dict[str, Any]:
    """Generate a PDF, DOCX, or Markdown file on disk and return a signed download URL."""
    clean_fmt = (fmt or "pdf").strip().lower().lstrip(".")
    if clean_fmt not in ("pdf", "docx", "md"):
        clean_fmt = "pdf"

    if clean_fmt == "pdf":
        data = render_pdf_bytes(title=title, content=content, subtitle=subtitle, author=author)
    elif clean_fmt == "docx":
        data = render_docx_bytes(title=title, content=content, subtitle=subtitle, author=author)
    else:
        header = f"# {title}\n"
        if subtitle:
            header += f"_{subtitle}_\n"
        header += "\n"
        data = (header + (content or "")).encode("utf-8")

    _cleanup_expired_docs()
    doc_id = uuid.uuid4().hex[:16]
    filename = _safe_filename(title, clean_fmt)
    target_dir = GENERATED_DOCS_DIR / doc_id
    target_dir.mkdir(parents=True, exist_ok=True)
    (target_dir / filename).write_bytes(data)

    exp = int(time.time()) + _DOC_TTL_SECONDS
    token = sign_doc_token(doc_id, filename, exp)
    settings = get_settings()
    base_url = (
        (settings.backend_public_url or "").strip().rstrip("/")
        or ("https://api.nipunaai.in" if settings.is_production else "http://localhost:8001")
    )
    download_url = f"{base_url}/api/v1/chat/documents/{doc_id}/{filename}?token={token}&exp={exp}"

    return {
        "result": {
            "doc_id": doc_id,
            "filename": filename,
            "format": clean_fmt.upper(),
            "size_bytes": len(data),
            "download_url": download_url,
            "markdown_link": f"[Download {filename}]({download_url})",
        }
    }


async def execute_docgen_action(action: str, params: dict[str, Any]) -> dict[str, Any]:
    """Dispatch built-in DOCGEN tool actions."""
    act = (action or "").upper()
    if act == "CREATE_DOCUMENT":
        title = str(params.get("title") or "Executive Report").strip()
        content = str(params.get("content") or "").strip()
        if not content:
            return {"result": None, "error": "Document content cannot be empty."}
        return create_document_artifact(
            title=title,
            content=content,
            fmt=str(params.get("format") or "pdf"),
            subtitle=str(params.get("subtitle") or ""),
            author=str(params.get("author") or ""),
        )
    return {"result": None, "error": f"Unknown DOCGEN action: {action}"}
