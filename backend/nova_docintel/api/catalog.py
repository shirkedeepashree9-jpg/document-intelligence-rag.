import sqlite3
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

from nova_docintel.ingestion.models import DocumentMetadata
from nova_docintel.ingestion.storage import open_database

from .http import ApiError
from .schemas import DocumentList, Identity, JobRecord, PublicDocument, ROLE_SCOPES, UploadMetadata

SCHEMA = """
CREATE TABLE IF NOT EXISTS api_jobs (
    job_id TEXT PRIMARY KEY, artifact_id TEXT NOT NULL, operation TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued', error_code TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS api_job_queue ON api_jobs(status, created_at);
CREATE TABLE IF NOT EXISTS api_job_context (
    job_id TEXT PRIMARY KEY REFERENCES api_jobs(job_id), request_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS api_uploads (
    artifact_id TEXT PRIMARY KEY, upload_job TEXT NOT NULL REFERENCES api_jobs(job_id),
    sha256 TEXT NOT NULL UNIQUE, metadata_json TEXT NOT NULL, payload BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS api_hidden (artifact_id TEXT PRIMARY KEY);
"""
VISIBLE = """
NOT EXISTS (SELECT 1 FROM api_hidden h WHERE h.artifact_id = d.artifact_id)
AND NOT EXISTS (
    SELECT 1 FROM api_uploads u JOIN api_jobs j ON j.job_id = u.upload_job
    WHERE u.artifact_id = d.artifact_id AND j.status <> 'succeeded'
)
"""


class Catalog:
    def __init__(self, path: Path, corpus: Path, max_pending: int) -> None:
        self.path, self.corpus, self.max_pending = path, corpus, max_pending

    @contextmanager
    def connect(self):
        with closing(open_database(self.path)) as db:
            db.executescript(SCHEMA)
            yield db

    def initialize(self) -> None:
        with self.connect() as db, db:
            db.execute("UPDATE api_jobs SET status='queued', updated_at=CURRENT_TIMESTAMP WHERE status='running'")

    def _visible(self, db: sqlite3.Connection, actor: Identity) -> list[DocumentMetadata]:
        rows = db.execute(f"SELECT d.metadata_json FROM documents d WHERE {VISIBLE} ORDER BY d.artifact_id").fetchall()
        allowed = ROLE_SCOPES[actor.role]
        docs = [DocumentMetadata.model_validate_json(row[0]) for row in rows]
        return [doc for doc in docs if allowed.intersection(doc.authorized_roles)]

    def list(self, actor: Identity, offset: int, limit: int) -> DocumentList:
        with self.connect() as db:
            docs = self._visible(db, actor)
        return DocumentList(
            documents=[PublicDocument.from_metadata(doc) for doc in docs[offset:offset + limit]],
            total=len(docs),
        )

    def allowed_ids(self, actor: Identity) -> frozenset[str]:
        with self.connect() as db:
            return frozenset(doc.artifact_id for doc in self._visible(db, actor))

    def _document(self, db: sqlite3.Connection, actor: Identity, artifact_id: str) -> DocumentMetadata:
        row = db.execute(
            f"SELECT d.metadata_json FROM documents d WHERE d.artifact_id=? AND {VISIBLE}", (artifact_id,)
        ).fetchone()
        if row is not None:
            result = DocumentMetadata.model_validate_json(row[0])
            if ROLE_SCOPES[actor.role].intersection(result.authorized_roles):
                return result
        raise ApiError(404, "document_not_found", "The requested document is unavailable.")

    def document(self, actor: Identity, artifact_id: str) -> PublicDocument:
        with self.connect() as db:
            return PublicDocument.from_metadata(self._document(db, actor, artifact_id))

    def source_pdf(self, actor: Identity, artifact_id: str) -> tuple[DocumentMetadata, bytes]:
        with self.connect() as db, db:
            db.execute("BEGIN")
            doc = self._document(db, actor, artifact_id)
            uploaded = db.execute("SELECT payload FROM api_uploads WHERE artifact_id=?", (artifact_id,)).fetchone()
            if uploaded:
                payload = uploaded[0]
            else:
                root = self.corpus.resolve()
                path = (root / doc.file).resolve()
                if path.parent != root or not path.is_file():
                    raise ApiError(404, "source_unavailable", "The source PDF is unavailable.")
                payload = path.read_bytes()
        if sha256(payload).hexdigest() != doc.sha256:
            raise ApiError(503, "source_integrity_failure", "The source PDF failed its integrity check.")
        return doc, payload

    def excerpt(self, actor: Identity, artifact_id: str, page: int) -> tuple[DocumentMetadata, str]:
        with self.connect() as db, db:
            db.execute("BEGIN")
            doc = self._document(db, actor, artifact_id)
            row = db.execute(
                "SELECT normalized_text FROM pages WHERE artifact_id=? AND page_number=?", (artifact_id, page)
            ).fetchone()
            if not row:
                raise ApiError(404, "page_not_found", "The requested page is unavailable.")
            return doc, row[0]

    def _ensure_capacity(self, db: sqlite3.Connection) -> None:
        count = db.execute("SELECT COUNT(*) FROM api_jobs WHERE status IN ('queued','running')").fetchone()[0]
        if count >= self.max_pending:
            raise ApiError(503, "job_queue_full", "The document job queue is full.", {"Retry-After": "5"})

    @staticmethod
    def _new_job(db: sqlite3.Connection, artifact_id: str, operation: str, request_id: str | None) -> str:
        job_id = uuid4().hex
        db.execute(
            "INSERT INTO api_jobs (job_id, artifact_id, operation) VALUES (?, ?, ?)", (job_id, artifact_id, operation)
        )
        if request_id:
            db.execute("INSERT INTO api_job_context VALUES (?, ?)", (job_id, request_id))
        return job_id

    def enqueue_upload(
        self, upload: UploadMetadata, payload: bytes, page_count: int, request_id: str | None = None,
    ) -> JobRecord:
        digest = sha256(payload).hexdigest()
        artifact = f"{upload.document_id}-v{upload.version}"
        try:
            meta = DocumentMetadata(
                **upload.model_dump(exclude={"synthetic"}), artifact_id=artifact, file=f"{artifact}.pdf",
                classification="Synthetic training data", fixture_reference=f"UPLOAD-{digest[:12]}",
                sha256=digest, page_count=page_count,
            )
        except ValidationError:
            raise ApiError(422, "invalid_metadata", "The PDF metadata is invalid.") from None
        with self.connect() as db, db:
            db.execute("BEGIN IMMEDIATE")
            for table in ("documents", "api_uploads"):
                if db.execute(
                    f"SELECT 1 FROM {table} WHERE artifact_id=? OR sha256=?", (artifact, digest)
                ).fetchone():
                    raise ApiError(409, "duplicate_document", "This artifact or PDF is already registered.")
            if db.execute("SELECT 1 FROM api_hidden WHERE artifact_id=?", (artifact,)).fetchone():
                raise ApiError(409, "retired_artifact", "A deleted artifact ID cannot be reused.")
            if meta.supersedes and not db.execute(
                f"SELECT 1 FROM documents d WHERE artifact_id=? AND {VISIBLE}", (meta.supersedes,)
            ).fetchone():
                raise ApiError(422, "invalid_predecessor", "The predecessor revision is unavailable.")
            self._ensure_capacity(db)
            job_id = self._new_job(db, artifact, "upload", request_id)
            db.execute("INSERT INTO api_uploads VALUES (?, ?, ?, ?, ?)", (
                artifact, job_id, digest, meta.model_dump_json(), payload,
            ))
        return self.job(job_id)

    def enqueue_delete(self, artifact_id: str, request_id: str | None = None) -> JobRecord:
        with self.connect() as db, db:
            db.execute("BEGIN IMMEDIATE")
            # Pending uploads cannot be deleted while the worker may be indexing them.
            status = db.execute("""
                SELECT j.status FROM api_uploads u JOIN api_jobs j ON j.job_id=u.upload_job WHERE u.artifact_id=?
            """, (artifact_id,)).fetchone()
            if status and status[0] in ("queued", "running"):
                raise ApiError(409, "upload_in_progress", "Wait for the upload job to finish.")
            latest = db.execute("""
                SELECT job_id, status FROM api_jobs WHERE artifact_id=? AND operation='delete'
                ORDER BY rowid DESC LIMIT 1
            """, (artifact_id,)).fetchone()
            if latest and latest["status"] in ("queued", "running", "succeeded"):
                job_id = latest["job_id"]
            else:
                if not latest and not status and not db.execute(
                    "SELECT 1 FROM documents WHERE artifact_id=?", (artifact_id,)
                ).fetchone():
                    raise ApiError(404, "document_not_found", "The requested document is unavailable.")
                self._ensure_capacity(db)
                db.execute("INSERT OR IGNORE INTO api_hidden VALUES (?)", (artifact_id,))
                job_id = self._new_job(db, artifact_id, "delete", request_id)
        return self.job(job_id)

    def job(self, job_id: str) -> JobRecord:
        with self.connect() as db:
            row = db.execute(
                "SELECT j.*, c.request_id FROM api_jobs j LEFT JOIN api_job_context c USING (job_id) WHERE j.job_id=?",
                (job_id,),
            ).fetchone()
        if row:
            return JobRecord.model_validate(dict(row))
        raise ApiError(404, "job_not_found", "The requested job is unavailable.")

    def claim(self) -> JobRecord | None:
        with self.connect() as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""
                SELECT j.*, c.request_id FROM api_jobs j LEFT JOIN api_job_context c USING (job_id)
                WHERE j.status='queued' ORDER BY j.rowid LIMIT 1
            """).fetchone()
            if row:
                db.execute(
                    "UPDATE api_jobs SET status='running', updated_at=CURRENT_TIMESTAMP WHERE job_id=?", (row["job_id"],)
                )
                return JobRecord.model_validate({**dict(row), "status": "running"})
        return None

    def job_counts(self) -> dict[tuple[str, str], int]:
        with self.connect() as db:
            rows = db.execute("SELECT operation, status, COUNT(*) FROM api_jobs GROUP BY operation, status").fetchall()
        return {(operation, status): count for operation, status, count in rows}

    def complete(self, job_id: str, error: str | None = None) -> None:
        with self.connect() as db, db:
            db.execute(
                "UPDATE api_jobs SET status=?, error_code=?, updated_at=CURRENT_TIMESTAMP WHERE job_id=?",
                ("failed" if error else "succeeded", error, job_id),
            )

    def upload(self, artifact_id: str) -> tuple[DocumentMetadata, bytes]:
        with self.connect() as db:
            row = db.execute(
                "SELECT metadata_json,payload FROM api_uploads WHERE artifact_id=?", (artifact_id,)
            ).fetchone()
            if row:
                return DocumentMetadata.model_validate_json(row[0]), row[1]
        raise ApiError(409, "upload_missing", "The queued PDF is unavailable.")
