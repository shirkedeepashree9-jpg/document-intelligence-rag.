# Architecture decisions

## 001 — Local execution

Accepted for the scaffold. Run the application on loopback and make model and vector services optional until their adapters exist. This keeps health checks runnable without container startup or model downloads.

## 002 — Canonical metadata and rebuildable indexes

Accepted for future implementation. Use SQLite for version history and stable evidence references. Treat Qdrant and the BM25 index as derived state so index rebuilds can recover from drift or tuning changes.

## 003 — Evidence and evaluation

Accepted for future implementation. Require citations to resolve to stored passages. Separate ranking metrics from answer and citation metrics so an evaluation can identify which stage needs work. Publish only measured results from documented runs.

## 004 — Model selection

Ingestion and dense search use Apache-2.0 all-MiniLM-L6-v2 at revision `e9a7bebe3474e74e8193da1a05abb5b5291dcb6a`. MiniLM emits 384-dimensional vectors and accepts 256 input tokens, including two special tokens. The generation model and hardware requirements remain deferred. Distribute model references separately from model weights.
