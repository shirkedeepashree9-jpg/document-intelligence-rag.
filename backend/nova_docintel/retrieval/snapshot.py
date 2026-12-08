import sqlite3
from contextlib import closing
from pathlib import Path

from nova_docintel.ingestion.models import DocumentMetadata

from .contracts import ChunkSource


def read_snapshot(path: Path) -> list[ChunkSource]:
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("""
            SELECT d.metadata_json, c.chunk_id, c.page_number, c.text,
                EXISTS (
                    SELECT 1 FROM documents AS successor
                    WHERE successor.supersedes = d.artifact_id
                )
            FROM chunks AS c JOIN documents AS d USING (artifact_id)
            ORDER BY d.artifact_id, c.page_number, c.start_offset
        """).fetchall()

    sources = []
    for metadata, chunk_id, page_number, text, is_superseded in rows:
        doc = DocumentMetadata.model_validate_json(metadata)
        sources.append(ChunkSource(
            document_id=doc.document_id, artifact_id=doc.artifact_id, chunk_id=chunk_id,
            version=doc.version, document_status="superseded" if is_superseded else doc.status,
            page_number=page_number, text=text, classification=doc.classification,
            authorized_roles=doc.authorized_roles, title=doc.title, filename=doc.file,
            machine_id=doc.machine_id, effective_date=doc.effective_date.isoformat(),
        ))
    return sources
