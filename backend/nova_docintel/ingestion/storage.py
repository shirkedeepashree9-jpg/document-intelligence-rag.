import sqlite3
from pathlib import Path

from .chunking import Chunk
from .models import DocumentMetadata
from .pdf import Page

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    artifact_id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL,
    version TEXT NOT NULL,
    sha256 TEXT NOT NULL UNIQUE,
    effective_date TEXT NOT NULL,
    document_status TEXT NOT NULL,
    supersedes TEXT,
    corpus_version TEXT NOT NULL,
    profile TEXT NOT NULL,
    metadata_json TEXT NOT NULL,
    UNIQUE (document_id, version)
);
CREATE TABLE IF NOT EXISTS pages (
    artifact_id TEXT NOT NULL REFERENCES documents(artifact_id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL CHECK (page_number > 0),
    normalized_text TEXT NOT NULL,
    has_text INTEGER NOT NULL CHECK (has_text IN (0, 1)),
    PRIMARY KEY (artifact_id, page_number)
);
CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY,
    artifact_id TEXT NOT NULL,
    page_number INTEGER NOT NULL,
    start_offset INTEGER NOT NULL CHECK (start_offset >= 0),
    end_offset INTEGER NOT NULL CHECK (end_offset > start_offset),
    token_count INTEGER NOT NULL CHECK (token_count >= 0),
    text TEXT NOT NULL,
    FOREIGN KEY (artifact_id, page_number) REFERENCES pages(artifact_id, page_number)
        ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS chunks_source ON chunks(artifact_id, page_number, start_offset);
CREATE TABLE IF NOT EXISTS ingestion_attempts (
    attempt_id INTEGER PRIMARY KEY,
    artifact_id TEXT,
    manifest_entry INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('ingested', 'duplicate', 'rechunked', 'failed')),
    detail TEXT,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


def open_database(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=30)
    try:
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.executescript(SCHEMA)
    except BaseException:
        connection.close()
        raise
    return connection


def save_document(
    db: sqlite3.Connection,
    metadata: DocumentMetadata,
    corpus_version: str,
    profile: str,
    pages: list[Page],
    chunks: list[Chunk],
) -> None:
    db.execute(
        """INSERT INTO documents
           (artifact_id, document_id, version, sha256, effective_date, document_status,
            supersedes, corpus_version, profile, metadata_json)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT(artifact_id) DO UPDATE SET
             profile = excluded.profile, corpus_version = excluded.corpus_version,
             document_status = excluded.document_status, metadata_json = excluded.metadata_json,
             effective_date = excluded.effective_date, supersedes = excluded.supersedes""",
        (
            metadata.artifact_id, metadata.document_id, metadata.version, metadata.sha256,
            metadata.effective_date.isoformat(), metadata.status, metadata.supersedes, corpus_version,
            profile, metadata.model_dump_json(),
        ),
    )
    db.execute("DELETE FROM pages WHERE artifact_id = ?", (metadata.artifact_id,))
    db.executemany(
        "INSERT INTO pages VALUES (?, ?, ?, ?)",
        [(metadata.artifact_id, page.number, page.text, bool(page.text.strip())) for page in pages],
    )
    db.executemany(
        "INSERT INTO chunks VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (chunk.chunk_id, metadata.artifact_id, chunk.page, chunk.start, chunk.end, chunk.token_count, chunk.text)
            for chunk in chunks
        ],
    )
