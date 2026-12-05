"""Document & spreadsheet text extraction for AI chat attachments.

Converts uploaded user files (PDF, Excel, CSV/TSV, Word, JSON, Markdown,
plain text, XML, YAML, logs) into clean, LLM-readable Markdown + summary
statistics so the Command Center can accurately read and analyze real files.
"""

from __future__ import annotations

import csv
import io
import json
import math
import os
from dataclasses import dataclass

MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB per file
DEFAULT_MAX_OUTPUT_CHARS = 24_000
MAX_TABLE_ROWS_PER_SHEET = 200
MAX_CSV_ROWS = 250


class FileExtractionError(ValueError):
    """Raised when an uploaded file cannot be parsed or is unsupported."""


@dataclass
class ExtractedFile:
    filename: str
    file_type: str
    size_bytes: int
    summary: str
    content: str
    char_count: int
    truncated: bool

    def to_prompt_block(self) -> str:
        """Render the extracted file as an unambiguous prompt block for the LLM."""
        size_label = _format_bytes(self.size_bytes)
        header = (
            f"=== FILE: {self.filename} | Type: {self.file_type} "
            f"| Size: {size_label} | {self.summary} ==="
        )
        return f"{header}\n{self.content}"


def _format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _decode_text(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "utf-16", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _truncate_text(text: str, max_chars: int) -> tuple[str, bool]:
    total = len(text)
    if total <= max_chars:
        return text, False
    marker = (
        f"\n\n[... content truncated at {max_chars:,} of {total:,} characters "
        f"to fit context window ...]"
    )
    keep = max(500, max_chars - len(marker))
    # Try to cut on a line boundary so we don't slice mid-row or mid-word.
    cut = text.rfind("\n", 0, keep)
    if cut < keep // 2:
        cut = keep
    return text[:cut].rstrip() + marker, True


def _clean_cell(val: object) -> str:
    if val is None:
        return ""
    s = str(val).replace("\r\n", " ").replace("\n", " ").replace("|", "\\|").strip()
    return s


def _try_parse_number(raw: object) -> float | None:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        f = float(raw)
        return f if math.isfinite(f) else None
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s:
        return None
    # Handle common currency/percentage/comma formatting: "$1,234.50", "₹45,000", "(120.5)"
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1].strip()
    s = s.lstrip("$₹€£¥").rstrip("%").replace(",", "").strip()
    if not s:
        return None
    try:
        f = float(s)
    except ValueError:
        return None
    if not math.isfinite(f):
        return None
    return -f if neg else f


def _format_num(val: float) -> str:
    if abs(val - round(val)) < 1e-9 and abs(val) < 1e15:
        return f"{int(round(val)):,}"
    return f"{val:,.2f}"


def _build_numeric_summary(headers: list[str], data_rows: list[list[object]]) -> str:
    if not headers or not data_rows:
        return ""
    stats_lines: list[str] = []
    for col_idx, header in enumerate(headers):
        col_name = header.strip() or f"Column {col_idx + 1}"
        nums: list[float] = []
        for row in data_rows:
            if col_idx < len(row):
                parsed = _try_parse_number(row[col_idx])
                if parsed is not None:
                    nums.append(parsed)
        if len(nums) >= max(2, len(data_rows) // 4) or (len(data_rows) == 1 and len(nums) == 1):
            total = sum(nums)
            avg = total / len(nums)
            stats_lines.append(
                f"- {col_name} ({len(nums)} numeric values): "
                f"sum={_format_num(total)}, avg={_format_num(avg)}, "
                f"min={_format_num(min(nums))}, max={_format_num(max(nums))}"
            )
    if not stats_lines:
        return ""
    return "Numeric Column Totals & Stats (computed across all rows):\n" + "\n".join(stats_lines)


def _rows_to_markdown_table(rows: list[list[object]], max_rows: int) -> tuple[str, list[str], list[list[object]]]:
    # Strip trailing completely empty rows and trim trailing empty columns per sheet.
    cleaned_rows: list[list[object]] = []
    max_cols = 0
    for row in rows:
        row_list = list(row)
        while row_list and (row_list[-1] is None or str(row_list[-1]).strip() == ""):
            row_list.pop()
        if any(cell is not None and str(cell).strip() != "" for cell in row_list):
            cleaned_rows.append(row_list)
            max_cols = max(max_cols, len(row_list))

    if not cleaned_rows or max_cols == 0:
        return "(Empty table)", [], []

    header_raw = cleaned_rows[0]
    headers = [
        _clean_cell(header_raw[i]) if i < len(header_raw) and _clean_cell(header_raw[i]) else f"Col {i + 1}"
        for i in range(max_cols)
    ]
    data_rows = cleaned_rows[1:]

    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * max_cols) + " |",
    ]
    shown_rows = data_rows[:max_rows]
    for row in shown_rows:
        cells = [_clean_cell(row[i]) if i < len(row) else "" for i in range(max_cols)]
        lines.append("| " + " | ".join(cells) + " |")

    if len(data_rows) > max_rows:
        lines.append(f"... ({len(data_rows) - max_rows:,} more rows omitted from preview)")

    return "\n".join(lines), headers, data_rows


def _extract_pdf(data: bytes, filename: str, max_chars: int) -> ExtractedFile:
    from pypdf import PdfReader

    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        raise FileExtractionError(f"Could not read PDF '{filename}': {exc}") from exc

    if reader.is_encrypted:
        try:
            res = reader.decrypt("")
            if not res:
                raise FileExtractionError(
                    f"PDF '{filename}' is password-protected and cannot be read."
                )
        except FileExtractionError:
            raise
        except Exception as exc:
            raise FileExtractionError(
                f"PDF '{filename}' is encrypted and cannot be read."
            ) from exc

    total_pages = len(reader.pages)
    if total_pages == 0:
        raise FileExtractionError(f"PDF '{filename}' contains no pages.")

    page_blocks: list[str] = []
    non_empty_pages = 0
    for idx, page in enumerate(reader.pages, start=1):
        try:
            page_text = (page.extract_text() or "").strip()
        except Exception:
            page_text = ""
        if page_text:
            non_empty_pages += 1
            page_blocks.append(f"[Page {idx}]\n{page_text}")

    joined = "\n\n".join(page_blocks).strip()
    if len(joined) < 10:
        raise FileExtractionError(
            f"PDF '{filename}' has {total_pages} page(s) but contains no extractable text "
            "(it may be a scanned image PDF). Please upload a searchable PDF or CSV/Excel/DOCX export."
        )

    body, truncated = _truncate_text(joined, max_chars)
    summary = f"{total_pages} page(s), {non_empty_pages} with text, {len(joined):,} chars"
    return ExtractedFile(
        filename=filename,
        file_type="PDF",
        size_bytes=len(data),
        summary=summary,
        content=body,
        char_count=len(joined),
        truncated=truncated,
    )


def _extract_excel(data: bytes, filename: str, max_chars: int) -> ExtractedFile:
    from openpyxl import load_workbook

    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception as exc:
        raise FileExtractionError(f"Could not open Excel workbook '{filename}': {exc}") from exc

    try:
        sheet_names = list(wb.sheetnames)
        if not sheet_names:
            raise FileExtractionError(f"Excel workbook '{filename}' has no worksheets.")

        sections: list[str] = []
        total_rows_all = 0
        for name in sheet_names:
            ws = wb[name]
            rows = [list(r) for r in ws.iter_rows(values_only=True)]
            table_md, headers, data_rows = _rows_to_markdown_table(
                rows, max_rows=MAX_TABLE_ROWS_PER_SHEET
            )
            total_rows_all += len(data_rows)
            stats = _build_numeric_summary(headers, data_rows)
            block_parts = [f"### Sheet: {name} ({len(data_rows):,} data rows, {len(headers)} columns)"]
            if stats:
                block_parts.append(stats)
            block_parts.append(table_md)
            sections.append("\n\n".join(block_parts))
    finally:
        wb.close()

    joined = "\n\n".join(sections).strip()
    body, truncated = _truncate_text(joined, max_chars)
    summary = f"{len(sheet_names)} sheet(s), {total_rows_all:,} data row(s)"
    return ExtractedFile(
        filename=filename,
        file_type="Excel (.xlsx)",
        size_bytes=len(data),
        summary=summary,
        content=body,
        char_count=len(joined),
        truncated=truncated,
    )


def _extract_csv(data: bytes, filename: str, is_tsv: bool, max_chars: int) -> ExtractedFile:
    text = _decode_text(data)
    if not text.strip():
        raise FileExtractionError(f"File '{filename}' is empty.")

    delimiter = "\t" if is_tsv else ","
    if not is_tsv:
        try:
            sample = text[:4096]
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            delimiter = dialect.delimiter
        except csv.Error:
            delimiter = ","

    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows = [row for row in reader]
    table_md, headers, data_rows = _rows_to_markdown_table(rows, max_rows=MAX_CSV_ROWS)
    stats = _build_numeric_summary(headers, data_rows)

    parts: list[str] = []
    if stats:
        parts.append(stats)
    parts.append(table_md)
    joined = "\n\n".join(parts).strip()

    body, truncated = _truncate_text(joined, max_chars)
    kind = "TSV" if is_tsv else "CSV"
    summary = f"{len(data_rows):,} data row(s), {len(headers)} column(s)"
    return ExtractedFile(
        filename=filename,
        file_type=kind,
        size_bytes=len(data),
        summary=summary,
        content=body,
        char_count=len(joined),
        truncated=truncated,
    )


def _extract_docx(data: bytes, filename: str, max_chars: int) -> ExtractedFile:
    from docx import Document
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    try:
        doc = Document(io.BytesIO(data))
    except Exception as exc:
        raise FileExtractionError(f"Could not open Word document '{filename}': {exc}") from exc

    blocks: list[str] = []
    para_count = 0
    table_count = 0

    for child in doc.element.body.iterchildren():
        if isinstance(child, CT_P):
            para = Paragraph(child, doc)
            text = para.text.strip()
            if text:
                para_count += 1
                style_name = (para.style.name or "").lower() if para.style else ""
                if "heading 1" in style_name:
                    blocks.append(f"# {text}")
                elif "heading 2" in style_name:
                    blocks.append(f"## {text}")
                elif "heading" in style_name:
                    blocks.append(f"### {text}")
                else:
                    blocks.append(text)
        elif isinstance(child, CT_Tbl):
            tbl = Table(child, doc)
            rows = [[cell.text.strip() for cell in row.cells] for row in tbl.rows]
            table_md, _, _ = _rows_to_markdown_table(rows, max_rows=MAX_TABLE_ROWS_PER_SHEET)
            if table_md != "(Empty table)":
                table_count += 1
                blocks.append(table_md)

    joined = "\n\n".join(blocks).strip()
    if not joined:
        raise FileExtractionError(f"Word document '{filename}' contains no readable text or tables.")

    body, truncated = _truncate_text(joined, max_chars)
    summary = f"{para_count} paragraph(s), {table_count} table(s), {len(joined):,} chars"
    return ExtractedFile(
        filename=filename,
        file_type="Word (.docx)",
        size_bytes=len(data),
        summary=summary,
        content=body,
        char_count=len(joined),
        truncated=truncated,
    )


def _extract_text_like(data: bytes, filename: str, ext: str, max_chars: int) -> ExtractedFile:
    if b"\x00" in data[:4096]:
        raise FileExtractionError(
            f"File '{filename}' appears to be binary and is not a supported text or document format."
        )

    text = _decode_text(data).strip()
    if not text:
        raise FileExtractionError(f"File '{filename}' is empty.")

    kind_map = {
        ".md": "Markdown",
        ".markdown": "Markdown",
        ".json": "JSON",
        ".jsonl": "JSON Lines",
        ".xml": "XML",
        ".yaml": "YAML",
        ".yml": "YAML",
        ".log": "Log",
        ".html": "HTML",
        ".htm": "HTML",
        ".sql": "SQL",
        ".txt": "Text",
    }
    file_type = kind_map.get(ext, "Text")

    if ext == ".json":
        try:
            parsed = json.loads(text)
            text = json.dumps(parsed, indent=2, ensure_ascii=False)
        except Exception:
            pass

    line_count = text.count("\n") + 1
    body, truncated = _truncate_text(text, max_chars)
    summary = f"{line_count:,} line(s), {len(text):,} chars"
    return ExtractedFile(
        filename=filename,
        file_type=file_type,
        size_bytes=len(data),
        summary=summary,
        content=body,
        char_count=len(text),
        truncated=truncated,
    )


def _extract_pptx(data: bytes, filename: str, max_chars: int) -> ExtractedFile:
    import re
    import xml.etree.ElementTree as ET
    import zipfile

    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except Exception as exc:
        raise FileExtractionError(f"Could not open PowerPoint '{filename}': {exc}") from exc

    with zf:
        slide_names = sorted(
            (n for n in zf.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
            key=lambda n: int(re.search(r"(\d+)\.xml$", n).group(1)),  # type: ignore[union-attr]
        )
        if not slide_names:
            raise FileExtractionError(f"PowerPoint '{filename}' contains no slides.")

        sections: list[str] = []
        for idx, slide_path in enumerate(slide_names, start=1):
            root = ET.fromstring(zf.read(slide_path))
            texts: list[str] = []
            for p_elem in root.iter():
                if p_elem.tag.endswith("}p"):
                    runs = [t.text for t in p_elem.iter() if t.tag.endswith("}t") and t.text]
                    line = "".join(runs).strip()
                    if line:
                        texts.append(line)

            notes_path = f"ppt/notesSlides/notesSlide{idx}.xml"
            notes_lines: list[str] = []
            if notes_path in zf.namelist():
                notes_root = ET.fromstring(zf.read(notes_path))
                for p_elem in notes_root.iter():
                    if p_elem.tag.endswith("}p"):
                        runs = [t.text for t in p_elem.iter() if t.tag.endswith("}t") and t.text]
                        line = "".join(runs).strip()
                        if line and not line.isdigit():
                            notes_lines.append(line)

            slide_parts = [f"### Slide {idx}"]
            if texts:
                slide_parts.append("\n".join(texts))
            else:
                slide_parts.append("_(No text on slide)_")
            if notes_lines:
                slide_parts.append("**Speaker Notes:** " + " ".join(notes_lines))
            sections.append("\n".join(slide_parts))

    joined = "\n\n".join(sections).strip()
    body, truncated = _truncate_text(joined, max_chars)
    summary = f"{len(slide_names)} slide(s), {len(joined):,} chars"
    return ExtractedFile(
        filename=filename,
        file_type="PowerPoint (.pptx)",
        size_bytes=len(data),
        summary=summary,
        content=body,
        char_count=len(joined),
        truncated=truncated,
    )


def _extract_opendocument(data: bytes, filename: str, ext: str, max_chars: int) -> ExtractedFile:
    import xml.etree.ElementTree as ET
    import zipfile

    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            if "content.xml" not in zf.namelist():
                raise FileExtractionError(f"OpenDocument '{filename}' is missing content.xml.")
            root = ET.fromstring(zf.read("content.xml"))
    except FileExtractionError:
        raise
    except Exception as exc:
        raise FileExtractionError(f"Could not open OpenDocument '{filename}': {exc}") from exc

    if ext == ".ods":
        sections: list[str] = []
        total_rows_all = 0
        sheet_count = 0
        for elem in root.iter():
            if elem.tag.endswith("}table"):
                sheet_count += 1
                sheet_name = elem.attrib.get(
                    "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}name",
                    f"Sheet {sheet_count}",
                )
                rows: list[list[object]] = []
                for row_el in elem:
                    if row_el.tag.endswith("}table-row"):
                        row_vals: list[object] = []
                        for cell_el in row_el:
                            if cell_el.tag.endswith("}table-cell"):
                                repeat = int(
                                    cell_el.attrib.get(
                                        "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}number-columns-repeated",
                                        "1",
                                    )
                                )
                                cell_text = " ".join("".join(p.itertext()).strip() for p in cell_el if p.tag.endswith("}p")).strip()
                                if repeat > 1 and not cell_text:
                                    # Skip huge trailing empty cell runs in ODS
                                    continue
                                row_vals.extend([cell_text] * min(repeat, 50))
                        if any(str(v).strip() for v in row_vals):
                            rows.append(row_vals)
                table_md, headers, data_rows = _rows_to_markdown_table(rows, max_rows=MAX_TABLE_ROWS_PER_SHEET)
                total_rows_all += len(data_rows)
                stats = _build_numeric_summary(headers, data_rows)
                parts = [f"### Sheet: {sheet_name} ({len(data_rows):,} data rows, {len(headers)} columns)"]
                if stats:
                    parts.append(stats)
                parts.append(table_md)
                sections.append("\n\n".join(parts))

        joined = "\n\n".join(sections).strip()
        if not joined:
            raise FileExtractionError(f"OpenDocument spreadsheet '{filename}' has no readable cells.")
        body, truncated = _truncate_text(joined, max_chars)
        return ExtractedFile(
            filename=filename,
            file_type="OpenDocument Spreadsheet (.ods)",
            size_bytes=len(data),
            summary=f"{sheet_count} sheet(s), {total_rows_all:,} data row(s)",
            content=body,
            char_count=len(joined),
            truncated=truncated,
        )

    # .odt / .odp
    blocks: list[str] = []
    for elem in root.iter():
        if elem.tag.endswith("}h"):
            txt = "".join(elem.itertext()).strip()
            if txt:
                blocks.append(f"## {txt}")
        elif elem.tag.endswith("}p"):
            txt = "".join(elem.itertext()).strip()
            if txt:
                blocks.append(txt)

    joined = "\n\n".join(blocks).strip()
    if not joined:
        raise FileExtractionError(f"OpenDocument '{filename}' contains no readable text.")
    body, truncated = _truncate_text(joined, max_chars)
    kind = "OpenDocument Presentation (.odp)" if ext == ".odp" else "OpenDocument Text (.odt)"
    return ExtractedFile(
        filename=filename,
        file_type=kind,
        size_bytes=len(data),
        summary=f"{len(blocks)} block(s), {len(joined):,} chars",
        content=body,
        char_count=len(joined),
        truncated=truncated,
    )


def _extract_rtf(data: bytes, filename: str, max_chars: int) -> ExtractedFile:
    import re

    raw = _decode_text(data)
    if not raw.lstrip().startswith("{\\rtf"):
        return _extract_text_like(data, filename, ext=".txt", max_chars=max_chars)

    # Remove destinations like {\fonttbl ...}, {\colortbl ...}, {\stylesheet ...}, {\info ...}
    cleaned = re.sub(r"\{\\\*(?:[^{}]|\{[^{}]*\})*\}", "", raw)
    for group in ("fonttbl", "colortbl", "stylesheet", "info", "pict", "object"):
        cleaned = re.sub(rf"\{{\\{group}(?:[^{{}}]|\{{[^{{}}]*\}})*\}}", "", cleaned)
    cleaned = re.sub(r"\\par[d]?\b", "\n", cleaned)
    cleaned = re.sub(r"\\tab\b", "\t", cleaned)
    cleaned = re.sub(r"\\line\b", "\n", cleaned)
    cleaned = re.sub(r"\\'([0-9a-fA-F]{2})", lambda m: bytes.fromhex(m.group(1)).decode("cp1252", errors="replace"), cleaned)
    cleaned = re.sub(r"\\[a-zA-Z]+-?\d*\s?", "", cleaned)
    cleaned = cleaned.replace("{", "").replace("}", "")
    text = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if not text:
        raise FileExtractionError(f"RTF document '{filename}' contains no readable text.")

    body, truncated = _truncate_text(text, max_chars)
    return ExtractedFile(
        filename=filename,
        file_type="Rich Text (.rtf)",
        size_bytes=len(data),
        summary=f"{text.count(chr(10)) + 1:,} line(s), {len(text):,} chars",
        content=body,
        char_count=len(text),
        truncated=truncated,
    )


def _extract_eml(data: bytes, filename: str, max_chars: int) -> ExtractedFile:
    import email
    import email.policy
    import re

    msg = email.message_from_bytes(data, policy=email.policy.default)
    headers: list[str] = []
    for field in ("Subject", "From", "To", "Cc", "Date"):
        val = msg.get(field)
        if val:
            headers.append(f"**{field}:** {val}")

    plain_parts: list[str] = []
    html_parts: list[str] = []
    attachments_list: list[str] = []

    for part in msg.walk():
        disp = part.get_content_disposition()
        part_name = part.get_filename()
        if disp == "attachment" or (part_name and disp != "inline"):
            payload = part.get_payload(decode=True) or b""
            attachments_list.append(f"- {part_name or 'attachment'} ({_format_bytes(len(payload))})")
            continue
        ctype = part.get_content_type()
        if ctype == "text/plain":
            try:
                plain_parts.append(part.get_content())
            except Exception:
                pass
        elif ctype == "text/html":
            try:
                html_parts.append(part.get_content())
            except Exception:
                pass

    body_text = "\n\n".join(p.strip() for p in plain_parts if p and p.strip())
    if not body_text and html_parts:
        raw_html = "\n".join(html_parts)
        stripped = re.sub(r"<(script|style)[^>]*>.*?</\1>", "", raw_html, flags=re.DOTALL | re.IGNORECASE)
        stripped = re.sub(r"<br\s*/?>", "\n", stripped, flags=re.IGNORECASE)
        stripped = re.sub(r"</(p|div|tr|li|h[1-6])>", "\n", stripped, flags=re.IGNORECASE)
        body_text = re.sub(r"<[^>]+>", "", stripped)
        body_text = re.sub(r"\n{3,}", "\n\n", body_text).strip()

    sections: list[str] = []
    if headers:
        sections.append("\n".join(headers))
    if body_text:
        sections.append(body_text)
    if attachments_list:
        sections.append("**Email Attachments:**\n" + "\n".join(attachments_list))

    joined = "\n\n".join(sections).strip()
    if not joined:
        raise FileExtractionError(f"Email file '{filename}' contains no readable content.")

    body, truncated = _truncate_text(joined, max_chars)
    summary = f"{len(attachments_list)} attachment(s), {len(joined):,} chars"
    return ExtractedFile(
        filename=filename,
        file_type="Email (.eml)",
        size_bytes=len(data),
        summary=summary,
        content=body,
        char_count=len(joined),
        truncated=truncated,
    )


def _extract_image_sync(data: bytes, filename: str, max_chars: int) -> ExtractedFile:
    from app.services.ai.media_extractor import _normalize_image, _run_tesseract_ocr

    norm_bytes, _, width, height, orig_format, exif_info = _normalize_image(data, filename)
    ocr_text = _run_tesseract_ocr(norm_bytes)
    sections: list[str] = [f"**Image Metadata:** {orig_format}, {width}×{height} px"]
    if exif_info:
        sections.append("**EXIF:** " + ", ".join(f"{k}: {v}" for k, v in exif_info.items()))
    if ocr_text:
        sections.append(f"### Extracted Text (OCR)\n{ocr_text}")

    joined = "\n\n".join(sections).strip()
    body, truncated = _truncate_text(joined, max_chars)
    return ExtractedFile(
        filename=filename,
        file_type=f"Image ({orig_format})",
        size_bytes=len(data),
        summary=f"{orig_format} {width}×{height}px",
        content=body,
        char_count=len(joined),
        truncated=truncated,
    )


_TEXT_EXTENSIONS = {
    ".txt", ".md", ".markdown", ".rst", ".tex", ".json", ".jsonl", ".ndjson",
    ".xml", ".svg", ".yaml", ".yml", ".toml", ".log", ".html", ".htm", ".sql",
    ".ini", ".cfg", ".conf", ".env", ".ics", ".vcf",
    ".py", ".js", ".ts", ".tsx", ".jsx", ".css", ".scss", ".less", ".sh", ".bash", ".zsh",
    ".go", ".rs", ".java", ".kt", ".swift", ".rb", ".php", ".c", ".cpp", ".h", ".hpp",
    ".cs", ".r", ".graphql", ".gql", ".proto", ".tf", ".hcl",
}

_UNSUPPORTED_BINARY_HINTS = {
    ".xls": "Legacy .xls files are not directly supported — please save/export as .xlsx or .csv.",
    ".doc": "Legacy .doc files are not directly supported — please save/export as .docx or .pdf.",
}


def extract_file_for_chat(
    data: bytes,
    filename: str,
    content_type: str | None = None,
    max_chars: int = DEFAULT_MAX_OUTPUT_CHARS,
) -> ExtractedFile:
    """Extract readable text and structured summaries from an uploaded chat file."""
    from app.services.ai.media_extractor import IMAGE_EXTENSIONS

    safe_name = os.path.basename(filename or "uploaded_file").strip() or "uploaded_file"
    if not data:
        raise FileExtractionError(f"File '{safe_name}' is empty (0 bytes).")
    if len(data) > MAX_UPLOAD_BYTES:
        raise FileExtractionError(
            f"File '{safe_name}' exceeds the {_format_bytes(MAX_UPLOAD_BYTES)} upload limit."
        )

    _, ext = os.path.splitext(safe_name)
    ext = ext.lower()
    ctype = (content_type or "").lower()

    if ext in _UNSUPPORTED_BINARY_HINTS:
        raise FileExtractionError(_UNSUPPORTED_BINARY_HINTS[ext])

    if ext in IMAGE_EXTENSIONS or ctype.startswith("image/"):
        if ext == ".svg" or ctype == "image/svg+xml":
            return _extract_text_like(data, safe_name, ext=".svg", max_chars=max_chars)
        return _extract_image_sync(data, safe_name, max_chars=max_chars)
    if ext == ".pdf" or ctype == "application/pdf":
        return _extract_pdf(data, safe_name, max_chars=max_chars)
    if ext in (".xlsx", ".xlsm") or "spreadsheetml" in ctype:
        return _extract_excel(data, safe_name, max_chars=max_chars)
    if ext == ".csv" or ctype == "text/csv":
        return _extract_csv(data, safe_name, is_tsv=False, max_chars=max_chars)
    if ext == ".tsv" or ctype == "text/tab-separated-values":
        return _extract_csv(data, safe_name, is_tsv=True, max_chars=max_chars)
    if ext == ".docx" or "wordprocessingml" in ctype:
        return _extract_docx(data, safe_name, max_chars=max_chars)
    if ext == ".pptx" or "presentationml" in ctype:
        return _extract_pptx(data, safe_name, max_chars=max_chars)
    if ext in (".odt", ".ods", ".odp") or "opendocument" in ctype:
        return _extract_opendocument(data, safe_name, ext=ext or ".odt", max_chars=max_chars)
    if ext == ".rtf" or ctype in ("application/rtf", "text/rtf"):
        return _extract_rtf(data, safe_name, max_chars=max_chars)
    if ext == ".eml" or ctype == "message/rfc822":
        return _extract_eml(data, safe_name, max_chars=max_chars)
    if ext in _TEXT_EXTENSIONS or ctype.startswith("text/") or "json" in ctype or "xml" in ctype:
        return _extract_text_like(data, safe_name, ext=ext or ".txt", max_chars=max_chars)

    raise FileExtractionError(
        f"Unsupported file type '{ext or ctype or 'unknown'}' for '{safe_name}'. "
        "Supported formats: Images (PNG, JPG, WEBP, GIF, SVG), PDF, PowerPoint (.pptx), "
        "Excel (.xlsx/.xlsm), OpenDocument (.odt/.ods/.odp), CSV/TSV, Word (.docx), RTF, "
        "Email (.eml), Audio (.mp3/.wav/.m4a), and text/code files."
    )


async def extract_file_for_chat_async(
    data: bytes,
    filename: str,
    content_type: str | None = None,
    max_chars: int = DEFAULT_MAX_OUTPUT_CHARS,
) -> ExtractedFile:
    """Async variant supporting Vision LLM / OCR for images & scanned PDFs and audio transcription."""
    from pypdf import PdfReader

    from app.services.ai.media_extractor import (
        AUDIO_EXTENSIONS,
        IMAGE_EXTENSIONS,
        extract_audio_async,
        extract_image_async,
        extract_scanned_pdf_async,
    )

    safe_name = os.path.basename(filename or "uploaded_file").strip() or "uploaded_file"
    if not data:
        raise FileExtractionError(f"File '{safe_name}' is empty (0 bytes).")
    if len(data) > MAX_UPLOAD_BYTES:
        raise FileExtractionError(
            f"File '{safe_name}' exceeds the {_format_bytes(MAX_UPLOAD_BYTES)} upload limit."
        )

    _, ext = os.path.splitext(safe_name)
    ext = ext.lower()
    ctype = (content_type or "").lower()

    if ext in IMAGE_EXTENSIONS or (ctype.startswith("image/") and ctype != "image/svg+xml" and ext != ".svg"):
        return await extract_image_async(data, safe_name, max_chars=max_chars)

    if ext in AUDIO_EXTENSIONS or ctype.startswith("audio/"):
        return await extract_audio_async(data, safe_name, ext=ext or ".audio", max_chars=max_chars)

    if ext == ".pdf" or ctype == "application/pdf":
        try:
            return _extract_pdf(data, safe_name, max_chars=max_chars)
        except FileExtractionError as exc:
            if "scanned image PDF" in str(exc):
                reader = PdfReader(io.BytesIO(data))
                return await extract_scanned_pdf_async(
                    data, safe_name, total_pages=len(reader.pages), max_chars=max_chars
                )
            raise

    return extract_file_for_chat(data, filename, content_type=content_type, max_chars=max_chars)
