import argparse
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from nova_docintel.embedding_model import DEFAULT_CHUNK_SIZE

from .chunking import Chunker
from .models import ChunkSettings
from .service import ingest_manifest
from .storage import open_database
from .tokenization import load_tokenizer

ROOT = Path(__file__).resolve().parents[3]


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest fictional Nova PDFs into SQLite.")
    parser.add_argument("--manifest", type=Path, default=ROOT / "data/synthetic/manifest.json")
    parser.add_argument("--db", type=Path, default=ROOT / "data/local/ingestion.sqlite3")
    parser.add_argument("--tokenizer", type=Path, default=ROOT / "data/local/minilm/tokenizer.json")
    parser.add_argument("--strategy", choices=("fixed", "recursive"), default="recursive")
    parser.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE)
    parser.add_argument("--overlap", type=int, default=50)
    args = parser.parse_args()
    try:
        settings = ChunkSettings(strategy=args.strategy, chunk_size=args.chunk_size, overlap=args.overlap)
        chunker = Chunker(load_tokenizer(args.tokenizer), settings)
        with closing(open_database(args.db)) as db:
            report = ingest_manifest(db, args.manifest, chunker)
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f"Ingestion could not run: {exc}", file=sys.stderr)
        return 2

    for failure in report.failures:
        print(failure, file=sys.stderr)
    print(
        f"Run: {report.outcomes['ingested']} ingested, {report.outcomes['rechunked']} rechunked, "
        f"{report.outcomes['duplicate']} duplicates, {report.outcomes['failed']} failures. "
        f"Database: {report.documents} documents, {report.chunks} chunks, {report.textless_pages} textless pages."
    )
    return int(bool(report.failures))


if __name__ == "__main__":
    raise SystemExit(main())
