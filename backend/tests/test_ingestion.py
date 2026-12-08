import json
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen.canvas import Canvas
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace
from tokenizers.processors import TemplateProcessing

from nova_docintel.ingestion.chunking import Chunker
from nova_docintel.ingestion.models import ChunkSettings
from nova_docintel.ingestion.pdf import Page, extract_pages, normalize
from nova_docintel.ingestion.service import ingest_manifest
from nova_docintel.ingestion.storage import open_database
from nova_docintel.ingestion.tokenization import TokenCounter


@pytest.fixture
def counter() -> TokenCounter:
    tokenizer = Tokenizer(WordLevel({"[UNK]": 0, "[CLS]": 1, "[SEP]": 2}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = Whitespace()
    tokenizer.post_processor = TemplateProcessing(
        single="[CLS] $A [SEP]", special_tokens=[("[CLS]", 1), ("[SEP]", 2)]
    )
    return TokenCounter(tokenizer, 32, "test-word-level")


@pytest.mark.parametrize("strategy", ["fixed", "recursive"])
def test_chunking_covers_every_character_and_respects_budget(counter: TokenCounter, strategy: Any) -> None:
    page = Page(7, "  alpha beta gamma delta.\n\nNext paragraph. " + " repeated words" * 25 + "  ")
    chunker = Chunker(counter, ChunkSettings(strategy=strategy, chunk_size=10, overlap=3))
    chunks = list(chunker.split(page, "fixture", "abc"))
    assert chunks == list(chunker.split(page, "fixture", "abc"))
    assert chunks[0].start == 0
    assert chunks[-1].end == len(page.text)
    assert len({chunk.chunk_id for chunk in chunks}) == len(chunks)
    for chunk in chunks:
        assert chunk.page == 7
        assert chunk.text == page.text[chunk.start:chunk.end]
        assert chunk.token_count == counter.count(chunk.text) <= 10
    for prior, current in zip(chunks, chunks[1:]):
        assert prior.start < current.start < prior.end
        assert counter.count(page.text[current.start:prior.end]) == 3


def test_recursive_prefers_paragraph_then_sentence(counter: TokenCounter) -> None:
    chunker = Chunker(counter, ChunkSettings(chunk_size=10, overlap=0))
    paragraph = Page(1, "one two three four five.\n\nSix seven eight nine ten eleven twelve thirteen.")
    sentence = Page(1, paragraph.text.replace("\n\n", " "))
    for page in (paragraph, sentence):
        assert next(chunker.split(page, "fixture", "abc")).text.rstrip() == "one two three four five."
    fixed = Chunker(counter, ChunkSettings(strategy="fixed", chunk_size=10, overlap=0))
    assert next(fixed.split(paragraph, "fixture", "abc")).token_count == 10


def test_special_tokens_reserved(counter: TokenCounter) -> None:
    assert counter.special_tokens == 2
    valid = Chunker(counter, ChunkSettings(chunk_size=30, overlap=0))
    assert counter.count(next(valid.split(Page(1, "x " * 40), "fixture", "abc")).text, special=True) == 32
    with pytest.raises(ValueError, match="30 content-token limit"):
        Chunker(counter, ChunkSettings(chunk_size=31, overlap=0))


def test_normalization_preserves_technical_text() -> None:
    assert normalize("NVM-101-E01\r\n12.50 mm\rTorque ±0.5 N·m; cafe\u0301\n") == (
        "NVM-101-E01\n12.50 mm\nTorque ±0.5 N·m; café\n"
    )


def pdf_bytes(*lines: str) -> bytes:
    output = BytesIO()
    canvas = Canvas(output, invariant=1)
    for line in lines:
        if line:
            canvas.drawString(50, 700, line)
        canvas.showPage()
    canvas.save()
    return output.getvalue()


def write_record(directory: Path, payload: bytes, doc: str, version: str = "1.0", **fields: Any) -> dict[str, Any]:
    artifact = f"{doc}-v{version}"
    filename = f"{artifact}.pdf"
    (directory / filename).write_bytes(payload)
    return {
        "artifact_id": artifact, "document_id": doc, "file": filename, "title": "Synthetic test",
        "document_type": "maintenance", "machine_id": "NVM-101", "version": version,
        "department": "Test", "classification": "Synthetic training data", "effective_date": "2025-01-15",
        "authorized_roles": ["Simulation Technician"], "status": "current",
        "fixture_reference": "SIM-TEST", "page_count": 1, "sha256": sha256(payload).hexdigest(),
        **fields,
    }


def write_manifest(directory: Path, *records: dict[str, Any]) -> Path:
    manifest = directory / "manifest.json"
    manifest.write_text(json.dumps({
        "company": "Nova Manufacturing", "fictional": True, "schema_version": 1,
        "corpus_version": "test", "document_count": len(records), "documents": records,
    }))
    return manifest


def test_physical_pages_ignore_printed_labels_and_keep_blank_pages(tmp_path: Path, counter: TokenCounter) -> None:
    original = pdf_bytes("Page 14 | NVM-101", "", "Page 99 | 12.50 mm")
    writer = PdfWriter(clone_from=PdfReader(BytesIO(original)))
    writer.set_page_label(0, 2, prefix="Appendix-")
    output = BytesIO()
    writer.write(output)
    payload = output.getvalue()
    assert [page.number for page in extract_pages(payload)] == [1, 2, 3]
    manifest = write_manifest(tmp_path, write_record(tmp_path, payload, "TEST", page_count=3))
    with closing(open_database(tmp_path / "test.sqlite3")) as db:
        summary = ingest_manifest(db, manifest, Chunker(counter, ChunkSettings(chunk_size=15, overlap=0)))
        assert (summary.documents, summary.chunks, summary.textless_pages) == (1, 2, 1)
        rows = db.execute("SELECT page_number, text FROM chunks ORDER BY page_number").fetchall()
        assert [(row[0], row[1].strip()) for row in rows] == [(1, "Page 14 | NVM-101"), (3, "Page 99 | 12.50 mm")]


def test_deduplication_versions_and_rechunking(tmp_path: Path, counter: TokenCounter) -> None:
    initial = pdf_bytes("Old interval 60 cycles for test NVM-101")
    latest = pdf_bytes("New interval 45 cycles for test NVM-101")
    old = write_record(tmp_path, initial, "TEST", status="superseded")
    new = write_record(tmp_path, latest, "TEST", "2.0", supersedes=old["artifact_id"])
    duplicate = write_record(tmp_path, initial, "COPY")
    manifest = write_manifest(tmp_path, old, new, duplicate)
    with closing(open_database(tmp_path / "test.sqlite3")) as db:
        chunker = Chunker(counter, ChunkSettings(chunk_size=15, overlap=0))
        first = ingest_manifest(db, manifest, chunker)
        assert first.outcomes == {"ingested": 2, "duplicate": 1}
        assert first.documents == first.chunks == 2
        second = ingest_manifest(db, manifest, chunker)
        assert second.outcomes == {"duplicate": 3}
        assert second.documents == second.chunks == 2
        rechunked = ingest_manifest(db, manifest, Chunker(counter, ChunkSettings(chunk_size=4, overlap=1)))
        assert rechunked.outcomes == {"rechunked": 2, "duplicate": 1}
        assert rechunked.documents == 2 and rechunked.chunks > 2
        assert db.execute("SELECT supersedes FROM documents WHERE version = '2.0'").fetchone()[0] == old["artifact_id"]

        changed = write_record(tmp_path, pdf_bytes("Changed PDF content"), "TEST", "2.0")
        result = ingest_manifest(db, write_manifest(tmp_path, changed), chunker)
        assert result.outcomes == {"failed": 1}
        assert "issue a new version" in result.failures[0]
        assert result.documents == 2


def test_malformed_pdf_and_metadata_do_not_block_later_documents(tmp_path: Path, counter: TokenCounter) -> None:
    malformed = write_record(tmp_path, b"%PDF-1.7\ntruncated", "BROKEN")
    invalid = write_record(tmp_path, pdf_bytes("Invalid metadata"), "INVALID", authorized_roles=[])
    valid = write_record(tmp_path, pdf_bytes("Surviving page"), "VALID")
    tampered = write_record(tmp_path, pdf_bytes("Expected"), "TAMPERED")
    (tmp_path / tampered["file"]).write_bytes(pdf_bytes("Different bytes"))
    manifest = write_manifest(tmp_path, malformed, invalid, tampered, valid)
    with closing(open_database(tmp_path / "test.sqlite3")) as db:
        summary = ingest_manifest(db, manifest, Chunker(counter, ChunkSettings(chunk_size=15, overlap=0)))
        assert summary.outcomes == {"failed": 3, "ingested": 1}
        assert (summary.documents, summary.chunks) == (1, 1)
        assert "PdfReadError" in summary.failures[0]
        assert "authorized_roles" in summary.failures[1]
        assert "SHA-256" in summary.failures[2]
        assert [row[0] for row in db.execute("SELECT status FROM ingestion_attempts ORDER BY attempt_id")] == [
            "failed", "failed", "failed", "ingested",
        ]
