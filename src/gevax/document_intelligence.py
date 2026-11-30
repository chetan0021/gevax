"""Bounded, local extraction and chunking for supported knowledge files."""

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_EXTRACTED_CHARACTERS = 1_000_000
MAX_PDF_PAGES = 250
MAX_DOCX_UNCOMPRESSED_BYTES = 30 * 1024 * 1024
MAX_DOCX_XML_BYTES = 20 * 1024 * 1024
CHUNK_MAX_CHARACTERS = 1800
CHUNK_OVERLAP_CHARACTERS = 240

MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
}


class DocumentExtractionError(ValueError):
    """The uploaded file cannot be safely extracted as supported text."""


@dataclass(frozen=True)
class ExtractedPage:
    page_number: int | None
    text: str


def safe_filename(value: str) -> str:
    name = Path(value.replace("\\", "/")).name
    name = "".join(ch for ch in name if ch.isprintable() and ch not in "\x00")
    return name[:255] or "uploaded-document"


def _extract_docx(data: bytes) -> str:
    try:
        with zipfile.ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if sum(entry.file_size for entry in entries) > MAX_DOCX_UNCOMPRESSED_BYTES:
                raise DocumentExtractionError("DOCX expands beyond the allowed extraction size.")
            document = next((entry for entry in entries if entry.filename == "word/document.xml"), None)
            if document is None or document.file_size > MAX_DOCX_XML_BYTES:
                raise DocumentExtractionError("DOCX document content is missing or too large.")
            xml = ElementTree.fromstring(archive.read(document))
    except DocumentExtractionError:
        raise
    except (zipfile.BadZipFile, ElementTree.ParseError, OSError, RuntimeError):
        raise DocumentExtractionError("DOCX could not be opened or parsed.") from None

    word_namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    paragraphs: list[str] = []
    for paragraph in xml.iter(f"{word_namespace}p"):
        text = "".join((run.text or "") for run in paragraph.iter(f"{word_namespace}t"))
        if text.strip():
            paragraphs.append(text.strip())
    return "\n\n".join(paragraphs)


def extract_document(filename: str, data: bytes) -> tuple[str, list[ExtractedPage], str]:
    """Return safe name, page-like extracted sections, and normalized media type."""
    safe_name = safe_filename(filename)
    extension = Path(safe_name).suffix.casefold()
    media_type = MEDIA_TYPES.get(extension)
    if media_type is None:
        raise DocumentExtractionError("Supported uploads are PDF, DOCX, TXT, and Markdown files.")
    if not data:
        raise DocumentExtractionError("The uploaded document is empty.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise DocumentExtractionError("The document exceeds the 10 MiB upload limit.")

    if extension == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise DocumentExtractionError("The file extension says PDF, but the content is not a PDF.")
        try:
            from pypdf import PdfReader
        except ImportError:
            raise DocumentExtractionError(
                "PDF support is not installed. Install the project dependencies and retry."
            ) from None
        try:
            reader = PdfReader(BytesIO(data), strict=True)
            if reader.is_encrypted:
                raise DocumentExtractionError("Password-protected PDFs are not supported.")
            if len(reader.pages) > MAX_PDF_PAGES:
                raise DocumentExtractionError("PDFs are limited to 250 pages.")
            pages = [
                ExtractedPage(index + 1, page.extract_text() or "")
                for index, page in enumerate(reader.pages)
            ]
        except DocumentExtractionError:
            raise
        except Exception:  # noqa: BLE001 - parser implementation exceptions are sanitized below
            raise DocumentExtractionError("PDF could not be parsed. It may be damaged or unsupported.") from None
    elif extension == ".docx":
        if not data.startswith(b"PK"):
            raise DocumentExtractionError("The file extension says DOCX, but the content is not a DOCX.")
        text = _extract_docx(data)
        pages = [ExtractedPage(None, text)]
    else:
        if b"\x00" in data:
            raise DocumentExtractionError("Text files containing binary data are not supported.")
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise DocumentExtractionError("Text files must use UTF-8 encoding.") from None
        pages = [ExtractedPage(None, text.replace("\r\n", "\n").replace("\r", "\n"))]

    total_chars = sum(len(page.text) for page in pages)
    if total_chars > MAX_EXTRACTED_CHARACTERS:
        raise DocumentExtractionError("Extracted text exceeds the 1,000,000 character limit.")
    if not any(page.text.strip() for page in pages):
        raise DocumentExtractionError(
            "No text was found. Scanned or image-only PDFs need OCR, which is not enabled."
        )
    return safe_name, pages, media_type


def _split_long_text(text: str, max_characters: int) -> list[str]:
    remaining = text.strip()
    parts: list[str] = []
    while len(remaining) > max_characters:
        boundary = max(
            remaining.rfind(" ", 0, max_characters + 1),
            remaining.rfind("\n", 0, max_characters + 1),
        )
        if boundary < max_characters // 2:
            boundary = max_characters
        parts.append(remaining[:boundary].strip())
        remaining = remaining[boundary:].strip()
    if remaining:
        parts.append(remaining)
    return parts


def chunk_pages(
    pages: list[ExtractedPage],
    *,
    max_characters: int = CHUNK_MAX_CHARACTERS,
    overlap_characters: int = CHUNK_OVERLAP_CHARACTERS,
) -> list[ExtractedPage]:
    """Split on paragraph/sentence boundaries while retaining page numbers and overlap."""
    if max_characters < 100 or not 0 <= overlap_characters < max_characters:
        raise ValueError("Chunk limits are invalid.")
    chunks: list[ExtractedPage] = []
    for page in pages:
        text = page.text.strip()
        if not text:
            continue
        segments: list[str] = []
        for paragraph in re.split(r"\n\s*\n", text):
            paragraph = " ".join(paragraph.split())
            if not paragraph:
                continue
            sentences = re.split(r"(?<=[.!?])\s+", paragraph)
            for sentence in sentences:
                segments.extend(_split_long_text(sentence, max_characters))

        current = ""
        page_chunks: list[str] = []
        for segment in segments:
            candidate = f"{current} {segment}".strip() if current else segment
            if current and len(candidate) > max_characters:
                page_chunks.append(current)
                overlap = current[-overlap_characters:].lstrip() if overlap_characters else ""
                current = f"{overlap} {segment}".strip() if overlap else segment
                if len(current) > max_characters:
                    page_chunks.extend(_split_long_text(current, max_characters)[:-1])
                    current = _split_long_text(current, max_characters)[-1]
            else:
                current = candidate
        if current:
            page_chunks.append(current)
        chunks.extend(ExtractedPage(page.page_number, chunk) for chunk in page_chunks if chunk)
    return chunks
