import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path

from .chunking import Chunker
from .models import CorpusManifest, DocumentMetadata
from .pdf import extract_pages
from .storage import save_document


@dataclass
class IngestionSummary:
    outcomes: Counter[str] = field(default_factory=Counter)
    failures: list[str] = field(default_factory=list)
    documents: int = 0
    chunks: int = 0
    textless_pages: int = 0


def ingest_manifest(db: sqlite3.Connection, manifest_path: Path, chunker: Chunker) -> IngestionSummary:
    manifest = CorpusManifest.model_validate_json(manifest_path.read_bytes())
    summary = IngestionSummary()
    root = manifest_path.resolve().parent
    for index, record in enumerate(manifest.documents, 1):
        artifact_id = None
        try:
            metadata = DocumentMetadata.model_validate(record)
            artifact_id = metadata.artifact_id
            path = (root / metadata.file).resolve()
            if path.parent != root:
                raise ValueError("PDF must reside in the corpus directory")
            payload = path.read_bytes()
            if sha256(payload).hexdigest() != metadata.sha256:
                raise ValueError("PDF SHA-256 differs from the manifest")

            with db:
                db.execute("BEGIN IMMEDIATE")
                outcome, detail = ingest_document(db, manifest.corpus_version, metadata, payload, chunker)
                db.execute(
                    "INSERT INTO ingestion_attempts (artifact_id, manifest_entry, status, detail) VALUES (?, ?, ?, ?)",
                    (artifact_id, index, outcome, detail),
                )
        except sqlite3.Error:
            raise
        except Exception as exc:
            outcome = "failed"
            detail = f"{type(exc).__name__}: {exc}"
            summary.failures.append(f"entry {index} ({artifact_id or 'invalid metadata'}): {detail}")
            with db:
                db.execute(
                    "INSERT INTO ingestion_attempts (artifact_id, manifest_entry, status, detail) VALUES (?, ?, ?, ?)",
                    (artifact_id, index, outcome, detail),
                )
        summary.outcomes[outcome] += 1

    summary.documents = db.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
    summary.chunks = db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    summary.textless_pages = db.execute("SELECT COUNT(*) FROM pages WHERE has_text = 0").fetchone()[0]
    return summary


def ingest_document(
    db: sqlite3.Connection, corpus_version: str, metadata: DocumentMetadata, payload: bytes, chunker: Chunker
) -> tuple[str, str | None]:
    existing = db.execute(
        "SELECT sha256, profile, metadata_json FROM documents WHERE artifact_id = ?", (metadata.artifact_id,)
    ).fetchone()
    if existing is not None and existing["sha256"] != metadata.sha256:
        raise ValueError("document version already exists with different PDF bytes; issue a new version")
    duplicate = db.execute("SELECT artifact_id FROM documents WHERE sha256 = ?", (metadata.sha256,)).fetchone()
    if duplicate is not None and duplicate["artifact_id"] != metadata.artifact_id:
        return "duplicate", f"same PDF as {duplicate['artifact_id']}"
    if existing is not None:
        if existing["metadata_json"] != metadata.model_dump_json():
            raise ValueError("manifest metadata changed for an existing document version")
        if existing["profile"] == chunker.profile:
            return "duplicate", "same document version, hash, and chunk profile"
    pages = extract_pages(payload)
    if len(pages) != metadata.page_count:
        raise ValueError(f"manifest reports {metadata.page_count} pages; PDF has {len(pages)}")
    chunks = [chunk for page in pages for chunk in chunker.split(page, metadata.artifact_id, metadata.sha256)]
    save_document(db, metadata, corpus_version, chunker.profile, pages, chunks)
    return ("rechunked" if existing is not None else "ingested"), None
