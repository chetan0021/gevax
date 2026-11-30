from __future__ import annotations

from io import BytesIO
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from gevax.document_intelligence import (
    MAX_UPLOAD_BYTES,
    DocumentExtractionError,
    ExtractedPage,
    chunk_pages,
    extract_document,
)


def _docx_bytes(xml: str) -> bytes:
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", xml)
    return buffer.getvalue()


def test_extracts_txt_and_markdown_as_utf8_with_normalized_newlines():
    name, pages, media = extract_document("..\\policies\\handbook.txt", b"\xef\xbb\xbfFirst\r\nSecond")
    assert name == "handbook.txt"
    assert pages == [ExtractedPage(None, "First\nSecond")]
    assert media == "text/plain"

    markdown = b"# Safety\n\nUse the exit route."
    assert extract_document("safety.MD", markdown)[1][0].text == markdown.decode()
    assert extract_document("safety.MD", markdown)[2] == "text/markdown"


def test_extracts_docx_paragraph_text_without_saving_the_original_file():
    xml = """<?xml version="1.0" encoding="UTF-8"?>
    <w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body><w:p><w:r><w:t>Emergency </w:t></w:r><w:r><w:t>procedure</w:t></w:r></w:p>
      <w:p><w:r><w:t>Call the site lead.</w:t></w:r></w:p></w:body>
    </w:document>"""
    name, pages, media = extract_document("safety.docx", _docx_bytes(xml))
    assert name == "safety.docx"
    assert pages == [ExtractedPage(None, "Emergency procedure\n\nCall the site lead.")]
    assert media.endswith("wordprocessingml.document")


def test_pdf_adapter_preserves_page_numbers(monkeypatch):
    class FakeReader:
        def __init__(self, _stream, strict):
            assert strict is True
            self.is_encrypted = False
            self.pages = [
                SimpleNamespace(extract_text=lambda: "First page text"),
                SimpleNamespace(extract_text=lambda: "Second page text"),
            ]

    monkeypatch.setitem(__import__("sys").modules, "pypdf", SimpleNamespace(PdfReader=FakeReader))
    _name, pages, media = extract_document("policy.pdf", b"%PDF-1.7\nmocked")
    assert pages == [ExtractedPage(1, "First page text"), ExtractedPage(2, "Second page text")]
    assert media == "application/pdf"


@pytest.mark.parametrize(
    ("filename", "data", "message"),
    [
        ("script.exe", b"text", "Supported uploads"),
        ("empty.txt", b"", "empty"),
        ("fake.pdf", b"not a pdf", "not a PDF"),
        ("binary.txt", b"\x00\x01", "binary"),
        ("invalid.txt", b"\xff", "UTF-8"),
        ("empty.md", b"  \n", "No text was found"),
        ("large.txt", b"x" * (MAX_UPLOAD_BYTES + 1), "10 MiB"),
    ],
)
def test_rejects_invalid_uploads(filename, data, message):
    with pytest.raises(DocumentExtractionError, match=message):
        extract_document(filename, data)


def test_rejects_docx_that_is_not_a_real_office_archive():
    with pytest.raises(DocumentExtractionError, match="could not be opened"):
        extract_document("broken.docx", b"PK but not a zip archive")


def test_chunks_at_sentence_and_word_boundaries_with_overlap_and_page_references():
    source = "Policy sentence one. " + ("Long policy phrase " * 180) + " Final sentence."
    chunks = chunk_pages([ExtractedPage(8, source)])
    assert len(chunks) >= 2
    assert all(len(chunk.text) <= 1800 for chunk in chunks)
    assert all(chunk.page_number == 8 for chunk in chunks)
    assert chunks[0].text.startswith("Policy sentence one.")
    assert chunks[-1].text.endswith("Final sentence.")
    assert set(chunks[0].text.split()) & set(chunks[1].text.split())


def test_chunking_rejects_invalid_limits():
    with pytest.raises(ValueError, match="Chunk limits"):
        chunk_pages([ExtractedPage(None, "some text")], max_characters=10)
