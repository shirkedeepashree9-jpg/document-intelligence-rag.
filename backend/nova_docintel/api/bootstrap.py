"""Initialize a new Compose catalog once and reconcile the existing vector index."""

import json

from nova_docintel.ingestion.chunking import Chunker
from nova_docintel.ingestion.models import ChunkSettings
from nova_docintel.ingestion.service import ingest_manifest
from nova_docintel.ingestion.tokenization import load_tokenizer
from nova_docintel.retrieval.snapshot import read_snapshot

from .runtime import Runtime


def bootstrap(runtime: Runtime) -> None:
    settings = runtime.settings
    with runtime.catalog.connect() as db, db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS api_bootstrap (
                id INTEGER PRIMARY KEY CHECK(id=1), state TEXT NOT NULL
            )
        """)
        marker = db.execute("SELECT state FROM api_bootstrap WHERE id=1").fetchone()
        if marker is None:
            occupied = db.execute(
                "SELECT EXISTS(SELECT 1 FROM documents UNION ALL SELECT 1 FROM api_hidden)"
            ).fetchone()
            state = "initialized" if occupied[0] else "seeding"
            db.execute("INSERT INTO api_bootstrap VALUES (1, ?)", (state,))
        else:
            state = marker[0]

    if state == "seeding":
        manifest = settings.corpus / "manifest.json"
        chunker = runtime.chunker or Chunker(
            load_tokenizer(settings.model_dir / "tokenizer.json"), ChunkSettings()
        )
        with runtime.catalog.connect() as db:
            summary = ingest_manifest(db, manifest, chunker)
        if summary.failures:
            raise RuntimeError(
                f"Synthetic corpus bootstrap failed for {len(summary.failures)} entries"
            )

    snapshot = read_snapshot(settings.db)
    with runtime._index(create=True) as index:
        report = (
            index.sync(snapshot).model_dump()
            if snapshot
            else {"upserted": 0, "unchanged": 0, "removed": 0}
        )

    with runtime.catalog.connect() as db, db:
        db.execute("UPDATE api_bootstrap SET state='initialized' WHERE id=1")
    print(
        json.dumps({"event": "bootstrap", "chunks": len(snapshot), **report}),
        flush=True,
    )
