# Roadmap

1. **Scaffold** — Establish the health contract, local frontend, test entry points, dependency locks, and optional service containers.
2. **Synthetic corpus and ingestion** — Create fictional document revisions, validate metadata, and persist documents and stable chunks in SQLite. Verify that repeated imports are idempotent.
3. **Retrieval and Q&A** — Add BM25 and Sentence Transformers with Qdrant, fuse rankings, then generate cited answers with local Ollama. Verify citations against stored evidence.
4. **Evaluation** — Publish the labeled query set, reproducible evaluation runner, and measured retrieval comparison. Include superseded revisions and unanswerable questions.
5. **Operational checks** — Exercise rebuilds, partial ingestion failures, timeouts, and latency under a documented local workload.
