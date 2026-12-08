# Local PDF ingestion

The CLI reads the fictional corpus manifest and stores verified PDF versions, normalized page text, chunks, and ingestion outcomes in SQLite. It makes no network requests. Obtain the tokenizer JSON once before the first run. Model weights and the Sentence Transformers runtime are unnecessary for ingestion.

## Setup and execution

Use the Python 3.11 virtual environment from the [README](../README.md#run-locally). Run the following from the repository root to obtain the pinned tokenizer.

```sh
mkdir -p data/local/minilm
curl -fL 'https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/e9a7bebe3474e74e8193da1a05abb5b5291dcb6a/tokenizer.json' -o data/local/minilm/tokenizer.json
```

The CLI verifies the tokenizer file's SHA-256. MiniLM has a 256-token input limit. The tokenizer adds two special tokens, leaving a maximum of 254 content tokens. [Pinned model configuration](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/blob/e9a7bebe3474e74e8193da1a05abb5b5291dcb6a/sentence_bert_config.json)

```sh
(cd backend && .venv/bin/python -m nova_docintel.ingestion)
(cd backend && .venv/bin/python -m nova_docintel.ingestion --strategy fixed --chunk-size 254 --overlap 50 --db ../data/local/fixed.sqlite3)
(cd backend && .venv/bin/python -m pytest)
```

The default strategy is recursive with a 254-content-token cap and 50-token overlap. It prefers paragraph breaks, then sentence breaks, then token boundaries. Fixed mode uses token boundaries directly. Both target the configured overlap and re-encode each text slice with and without special tokens. Page boundaries end the overlap. Contextual retokenization at a split can affect the exact overlap. Oversized chunk settings fail before ingestion.

Use `--manifest`, `--db`, and `--tokenizer` to override file locations. Successful runs return 0. A run with document failures returns 1 and continues processing the other entries. Startup, manifest-level, and database errors return 2.

## Storage and provenance

- `documents` stores the artifact ID, document family, version, effective date, manifest status, predecessor link, and verified PDF SHA-256. Identical bytes are deduplicated across artifact IDs. Altered bytes for an existing version require a new version.
- `pages` stores every physical PDF page in 1-based order, including textless pages. Normalization standardizes line endings and canonical Unicode while preserving IDs, punctuation, and units.
- `chunks` stores an exact slice of a single normalized page. Offsets are 0-based Unicode character positions with an exclusive end. The chunk ID depends on the artifact, source hash, chunking profile, and page span.
- `ingestion_attempts` records ingested, duplicate, rechunked, and failed outcomes. An identical version and profile is skipped on reruns. Changes to the chunking profile replace existing chunks for matching versions in one transaction per document. Use separate databases to retain two profiles simultaneously.

The default database is `data/local/ingestion.sqlite3`, which is ignored by Git. pypdf extracts existing text. Pages without extractable text are recorded and counted, and documents with no extractable text fail. OCR and reconstruction of visual reading order are outside this pipeline.
