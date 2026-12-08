# Local embeddings and dense search

Nova uses the pinned [all-MiniLM-L6-v2 model](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/e9a7bebe3474e74e8193da1a05abb5b5291dcb6a). It produces 384-dimensional unit vectors on CPU. The model loads lazily once per resolved model directory per process. The CLI uses local files only. It checks the weights and tokenizer hashes and verifies the 256-token limit before encoding. Ingestion uses the same tokenizer and defaults to 254 content tokens with 50 tokens of overlap.

## Prepare and index

Use the Python 3.11 environment described in the [README](../README.md#run-locally). If updating an existing environment, install the current lock with `backend/.venv/bin/python -m pip install -r backend/requirements.lock.txt`.

Download the pinned model once from the repository root. The artifacts go in the Git-ignored local data directory.

```sh
mkdir -p data/local/minilm/1_Pooling
nova_model_url='https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/e9a7bebe3474e74e8193da1a05abb5b5291dcb6a'
for nova_asset in config.json config_sentence_transformers.json sentence_bert_config.json modules.json tokenizer.json tokenizer_config.json special_tokens_map.json vocab.txt 1_Pooling/config.json model.safetensors; do
  curl -fL "$nova_model_url/$nova_asset" -o "data/local/minilm/$nova_asset" || break
done
```

Re-ingest if you previously indexed or chunked against MPNet. A profile change rebuilds the SQLite chunks and the index sync removes obsolete points.

```sh
(cd backend && .venv/bin/python -m nova_docintel.ingestion)
(cd backend && .venv/bin/python -m nova_docintel.retrieval --batch-size 16 index)
(cd backend && .venv/bin/python -m nova_docintel.retrieval search "What is the maintenance interval for the Morrow Index Carousel and where should a technician record the acknowledgment?" --role "Maintenance Planner" --document-id NOV-MNT-NVM-103 --top-k 2)
```

Search returns cosine score, source text, page number, storage and document IDs, version, classification, and authorized roles. Authorization requires an exact role intersection and a permitted classification. Filters run in Qdrant before the `top_k` limit. By default, search includes current and issued documents. Pass `--document-id` and `--version` to target a specific historical source. CLI scopes simulate authorization for local testing. An application integration must supply scopes from trusted identity and policy.

## Storage and updates

Host CLI runs use embedded Qdrant in `data/local/qdrant/` by default. The [Compose deployment](DEPLOYMENT.md) connects to `http://qdrant:6333` on its internal network. A host CLI can use a separately configured loopback Qdrant server via `NOVA_QDRANT_URL` or `--qdrant-url`. The process environment also accepts an optional `NOVA_QDRANT_API_KEY`.

The SQLite embedding cache stores embeddings by text SHA-256 and a fingerprint of model ID, pinned revision, preprocessing, and dimension. Search queries are encoded without being stored. The index derives point IDs from chunk IDs and synchronizes a dedicated collection against a complete SQLite snapshot. Repeating an unchanged sync skips inference and keeps the existing points. Chunk replacements and rows removed from the snapshot remove obsolete points. Qdrant sync should have one writer per collection. A failed sync is retryable from the same SQLite source and may leave missing entries until it completes.

```sh
(cd backend && .venv/bin/python -m nova_docintel.retrieval delete NOV-MNT-NVM-103 --version 1.0)
```

Deletion applies to the index. A later sync restores a document if it is still in SQLite. Omit `--version` to delete every indexed revision in the family.
