# Project specification

Nova Manufacturing is fictional. The intended user is a fictional maintenance or quality engineer who needs to locate the applicable instruction in a controlled document set. Example questions ask which revision governs a maintenance interval on a fictional assembly line.

## Scaffold acceptance criteria

- `GET /health` returns HTTP 200 with a Pydantic-validated liveness response.
- The local React page displays the API status and handles failed requests.
- The test suite runs without external services or model weights.
- The repository documents local setup, dependency versions, the synthetic data policy, and the planned evaluation.

## Future RAG acceptance criteria

- Ingest project-authored synthetic work instructions, quality procedures, and maintenance bulletins with stable IDs, revisions, effective dates, and section references.
- Answer with document, revision, and section citations that resolve to the supporting passage. Abstain when evidence is insufficient. Report conflicting revisions when applicability remains ambiguous.
- Compare BM25, dense retrieval, and hybrid retrieval against the same held-out queries and annotated passages. Hold the answer model and prompt constant for end-to-end comparisons.
- Report Recall@k, nDCG@k, citation support, abstention performance, and p95 latency. Record corpus revision, scoring rubric, hardware, and run configuration with published results.

Only synthetic documents and operational data are in scope. Real industrial data, external model APIs, and cloud dependencies are outside project scope.
