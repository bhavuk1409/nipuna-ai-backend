"""Vision, OCR, scanned-PDF, and audio transcription extractors for chat attachments."""

from __future__ import annotations

import base64
import io
import logging
import os
import shutil
import subprocess
import tempfile
from typing import TYPE_CHECKING

import httpx

from app.config import get_settings

if TYPE_CHECKING:
    from app.services.ai.file_extractor import ExtractedFile

logger = logging.getLogger(__name__)

IMAGE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".bmp",
    ".tiff",
    ".tif",
}

AUDIO_EXTENSIONS = {
    ".mp3",
    ".wav",
    ".m4a",
    ".ogg",
    ".flac",
    ".webm",
}

_MAX_IMAGE_EDGE_PX = 2048
_MAX_SCANNED_PDF_PAGES = 5

_VISION_PROMPT = (
    "Extract all information from this image accurately for business & document analysis.\n"
    "1. Transcribe all visible text verbatim (headings, labels, numbers, dates, IDs, totals, footnotes).\n"
    "2. If there are tables, invoices, receipts, forms, or spreadsheets, format them as clean Markdown tables.\n"
    "3. If there are charts, diagrams, or screenshots, summarize the key metrics, axes, trends, and UI state.\n"
    "Do not invent or guess unreadable values; mark unclear text as [unclear]."
)


def _normalize_image(data: bytes, filename: str) -> tuple[bytes, str, int, int, str, dict[str, str]]:
    """Validate and normalize an image via Pillow, returning (bytes, mime, w, h, format, exif)."""
    from PIL import ExifTags, Image

    from app.services.ai.file_extractor import FileExtractionError

    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as exc:
        raise FileExtractionError(f"Could not open image '{filename}': {exc}") from exc

    orig_format = (img.format or "IMAGE").upper()
    width, height = img.size

    exif_info: dict[str, str] = {}
    try:
        raw_exif = img.getexif()
        if raw_exif:
            wanted = {"Make", "Model", "DateTime", "DateTimeOriginal", "Software"}
            for tag_id, val in raw_exif.items():
                name = ExifTags.TAGS.get(tag_id, "")
                if name in wanted and val:
                    exif_info[name] = str(val).strip()
    except Exception:
        pass

    # Use first frame for animated images (GIF/TIFF)
    if getattr(img, "is_animated", False):
        img.seek(0)

    if max(width, height) > _MAX_IMAGE_EDGE_PX:
        img = img.copy()
        img.thumbnail((_MAX_IMAGE_EDGE_PX, _MAX_IMAGE_EDGE_PX), Image.Resampling.LANCZOS)

    has_alpha = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
    out = io.BytesIO()
    if has_alpha:
        if img.mode != "RGBA":
            img = img.convert("RGBA")
        img.save(out, format="PNG", optimize=True)
        mime = "image/png"
    else:
        if img.mode != "RGB":
            img = img.convert("RGB")
        img.save(out, format="JPEG", quality=88, optimize=True)
        mime = "image/jpeg"

    return out.getvalue(), mime, width, height, orig_format, exif_info


def _run_tesseract_ocr(image_bytes: bytes) -> str:
    """Run local Tesseract CLI OCR if installed; returns empty string if unavailable."""
    tesseract_bin = shutil.which("tesseract")
    if not tesseract_bin:
        return ""
    try:
        proc = subprocess.run(
            [tesseract_bin, "stdin", "stdout", "--psm", "3"],
            input=image_bytes,
            capture_output=True,
            timeout=20,
            check=False,
        )
        if proc.returncode == 0:
            return proc.stdout.decode("utf-8", errors="replace").strip()
    except Exception as exc:
        logger.debug("Tesseract OCR failed: %s", exc)
    return ""


async def _describe_image_with_vision(
    image_bytes: bytes,
    mime_type: str,
    prompt: str = _VISION_PROMPT,
) -> tuple[str | None, str | None]:
    """Call OpenAI or Groq Vision API if configured. Returns (text, provider_label)."""
    settings = get_settings()
    b64 = base64.b64encode(image_bytes).decode("ascii")
    data_url = f"data:{mime_type};base64,{b64}"

    messages = [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": prompt},
                {"type": "image_url", "image_url": {"url": data_url}},
            ],
        }
    ]

    if settings.openai_api_key:
        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {settings.openai_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={"model": "gpt-4o-mini", "messages": messages, "max_tokens": 2500},
                )
                if resp.status_code == 200:
                    text = (resp.json()["choices"][0]["message"]["content"] or "").strip()
                    if text:
                        return text, "OpenAI Vision"
                else:
                    logger.warning("OpenAI vision returned HTTP %s: %s", resp.status_code, resp.text[:200])
        except Exception as exc:
            logger.warning("OpenAI vision call failed: %s", exc)

    if settings.groq_api_key:
        vision_model = os.getenv("GROQ_VISION_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct")
        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={
                        "Authorization": f"Bearer {settings.groq_api_key}",
                        "Content-Type": "application/json",
                    },
                    json={"model": vision_model, "messages": messages, "max_tokens": 2500},
                )
                if resp.status_code == 200:
                    text = (resp.json()["choices"][0]["message"]["content"] or "").strip()
                    if text:
                        return text, "Groq Vision"
                else:
                    logger.debug("Groq vision (%s) returned HTTP %s", vision_model, resp.status_code)
        except Exception as exc:
            logger.debug("Groq vision call failed: %s", exc)

    return None, None


async def extract_image_async(data: bytes, filename: str, max_chars: int) -> ExtractedFile:
    """Extract metadata, OCR text, and AI visual analysis from an uploaded image."""
    from app.services.ai.file_extractor import ExtractedFile, _truncate_text

    norm_bytes, mime, width, height, orig_format, exif_info = _normalize_image(data, filename)

    vision_text, vision_provider = await _describe_image_with_vision(norm_bytes, mime)
    ocr_text = "" if vision_text else _run_tesseract_ocr(norm_bytes)

    sections: list[str] = [f"**Image Metadata:** {orig_format}, {width}×{height} px"]
    if exif_info:
        exif_str = ", ".join(f"{k}: {v}" for k, v in exif_info.items())
        sections.append(f"**EXIF:** {exif_str}")

    if vision_text:
        sections.append(f"### Visual & Text Extraction ({vision_provider})\n{vision_text}")
    elif ocr_text:
        sections.append(f"### Extracted Text (OCR)\n{ocr_text}")
    else:
        sections.append(
            "_Note: Image uploaded successfully, but no Vision LLM key (`OPENAI_API_KEY` or "
            "vision-enabled `GROQ_VISION_MODEL`) or local `tesseract` OCR binary is active in this "
            "environment to read text inside the image._"
        )

    joined = "\n\n".join(sections).strip()
    body, truncated = _truncate_text(joined, max_chars)
    mode_label = vision_provider or ("OCR" if ocr_text else "metadata")
    summary = f"{orig_format} {width}×{height}px ({mode_label})"

    return ExtractedFile(
        filename=filename,
        file_type=f"Image ({orig_format})",
        size_bytes=len(data),
        summary=summary,
        content=body,
        char_count=len(joined),
        truncated=truncated,
    )


def _render_pdf_pages_to_images(data: bytes, max_pages: int = _MAX_SCANNED_PDF_PAGES) -> list[tuple[int, bytes, str]]:
    """Render scanned PDF pages to PNG via pdftoppm, or extract embedded images via pypdf."""
    images: list[tuple[int, bytes, str]] = []

    pdftoppm_bin = shutil.which("pdftoppm")
    if pdftoppm_bin:
        try:
            with tempfile.TemporaryDirectory() as tmpdir:
                pdf_path = os.path.join(tmpdir, "input.pdf")
                out_prefix = os.path.join(tmpdir, "page")
                with open(pdf_path, "wb") as f:
                    f.write(data)
                proc = subprocess.run(
                    [pdftoppm_bin, "-png", "-r", "150", "-f", "1", "-l", str(max_pages), pdf_path, out_prefix],
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
                if proc.returncode == 0:
                    rendered = sorted(
                        name for name in os.listdir(tmpdir) if name.startswith("page") and name.endswith(".png")
                    )
                    for idx, name in enumerate(rendered[:max_pages], start=1):
                        with open(os.path.join(tmpdir, name), "rb") as img_f:
                            images.append((idx, img_f.read(), "image/png"))
                    if images:
                        return images
        except Exception as exc:
            logger.debug("pdftoppm rendering failed: %s", exc)

    # Fallback: extract embedded raster images from pypdf pages
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(data))
        for page_idx, page in enumerate(reader.pages[:max_pages], start=1):
            for img_file in getattr(page, "images", []) or []:
                img_data = getattr(img_file, "data", None)
                if img_data:
                    images.append((page_idx, img_data, "image/png"))
                    break
    except Exception as exc:
        logger.debug("pypdf embedded image extraction failed: %s", exc)

    return images


async def extract_scanned_pdf_async(
    data: bytes,
    filename: str,
    total_pages: int,
    max_chars: int,
) -> ExtractedFile:
    """OCR / Vision fallback for scanned image-only PDFs."""
    from app.services.ai.file_extractor import ExtractedFile, FileExtractionError, _truncate_text

    page_images = _render_pdf_pages_to_images(data, max_pages=_MAX_SCANNED_PDF_PAGES)
    if not page_images:
        raise FileExtractionError(
            f"PDF '{filename}' has {total_pages} page(s) with no extractable text and no renderable images."
        )

    page_blocks: list[str] = []
    for page_num, raw_img, _ in page_images:
        try:
            norm_bytes, mime, _, _, _, _ = _normalize_image(raw_img, f"{filename}#page-{page_num}")
        except FileExtractionError:
            continue
        vision_text, _ = await _describe_image_with_vision(norm_bytes, mime)
        text = vision_text or _run_tesseract_ocr(norm_bytes)
        if text:
            page_blocks.append(f"[Page {page_num} (OCR)]\n{text}")

    joined = "\n\n".join(page_blocks).strip()
    if not joined:
        raise FileExtractionError(
            f"PDF '{filename}' ({total_pages} page(s)) appears to be a scanned image PDF, "
            "and no Vision LLM key or local OCR tool is active to read it."
        )

    if total_pages > _MAX_SCANNED_PDF_PAGES:
        joined += f"\n\n[... OCR limited to first {_MAX_SCANNED_PDF_PAGES} of {total_pages} pages ...]"

    body, truncated = _truncate_text(joined, max_chars)
    summary = f"{total_pages} page(s), {len(page_blocks)} OCR'd, {len(joined):,} chars"
    return ExtractedFile(
        filename=filename,
        file_type="PDF (OCR)",
        size_bytes=len(data),
        summary=summary,
        content=body,
        char_count=len(joined),
        truncated=truncated,
    )


async def extract_audio_async(data: bytes, filename: str, ext: str, max_chars: int) -> ExtractedFile:
    """Transcribe an uploaded audio file via Groq Whisper or OpenAI Whisper."""
    from app.services.ai.file_extractor import ExtractedFile, FileExtractionError, _truncate_text

    settings = get_settings()
    transcript = ""
    provider_label = ""

    if settings.groq_api_key:
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                resp = await client.post(
                    "https://api.groq.com/openai/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {settings.groq_api_key}"},
                    files={"file": (filename, data)},
                    data={"model": "whisper-large-v3-turbo"},
                )
                if resp.status_code == 200:
                    transcript = (resp.json().get("text") or "").strip()
                    provider_label = "Groq Whisper"
                else:
                    logger.warning("Groq Whisper returned HTTP %s: %s", resp.status_code, resp.text[:200])
        except Exception as exc:
            logger.warning("Groq Whisper failed: %s", exc)

    if not transcript and settings.openai_api_key:
        try:
            async with httpx.AsyncClient(timeout=60.0) as client:
                resp = await client.post(
                    "https://api.openai.com/v1/audio/transcriptions",
                    headers={"Authorization": f"Bearer {settings.openai_api_key}"},
                    files={"file": (filename, data)},
                    data={"model": "whisper-1"},
                )
                if resp.status_code == 200:
                    transcript = (resp.json().get("text") or "").strip()
                    provider_label = "OpenAI Whisper"
                else:
                    logger.warning("OpenAI Whisper returned HTTP %s: %s", resp.status_code, resp.text[:200])
        except Exception as exc:
            logger.warning("OpenAI Whisper failed: %s", exc)

    if not transcript:
        raise FileExtractionError(
            f"Could not transcribe audio '{filename}'. Ensure GROQ_API_KEY or OPENAI_API_KEY is configured and the audio contains speech."
        )

    body, truncated = _truncate_text(transcript, max_chars)
    summary = f"transcribed via {provider_label}, {len(transcript):,} chars"
    return ExtractedFile(
        filename=filename,
        file_type=f"Audio ({ext})",
        size_bytes=len(data),
        summary=summary,
        content=body,
        char_count=len(transcript),
        truncated=truncated,
    )
