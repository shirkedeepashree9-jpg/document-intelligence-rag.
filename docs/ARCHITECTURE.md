# Architecture

## Scaffold

`backend/nova_docintel/main.py` composes the FastAPI application. The health router owns its Pydantic response contract. The React app fetches the health endpoint through Vite's local proxy. Pytest exercises the HTTP contract in process. The [retrieval package](RETRIEVAL.md) defines a shared typed search interface for all five strategies. The [Compose stack](DEPLOYMENT.md) runs Qdrant behind the application and connects to host-native Ollama.

The [ingestion CLI](INGESTION.md) verifies manifest metadata and PDF hashes, extracts text by physical page, and saves versions and page-local chunks in SQLite. The [vector CLI](VECTOR_SEARCH.md) uses the matching MiniLM model to generate embeddings, caches them in SQLite, and syncs a cosine collection in local or server-mode Qdrant. Dense search applies role, classification, and version filters before ranking.

The [REST API](REST_API.md) maps signed API roles to corpus roles and intersects the vector query with the visible SQLite catalog. A durable SQLite job queue controls when uploads become searchable and when deleted revisions disappear. The API publishes answer citations only after the grounded answer service validates them.

## Planned boundaries

| Boundary | Responsibility |
| --- | --- |
| API | Validate requests and return answers, evidence references, or an abstention |
| Application | Coordinate ingestion and Q&A through typed interfaces |
| Document store | Keep document metadata, revisions, chunk text, and ingestion state in SQLite |
| Retrieval | Use one filtered Qdrant corpus for MiniLM and BM25, with optional rank fusion, cross-encoder reranking, or guarded query rewriting |
| Generation | Use local Ollama to select exact excerpts from authorized evidence and map them to physical PDF pages |
| Evaluation | Run repeatable retrieval and citation checks on labeled synthetic queries |

SQLite is the canonical store. Search indexes should be rebuildable from it using stable chunk IDs. During ingestion, publish a revision for queries only after its index entries are available. Evaluate revision filtering separately from ranking. Keep dependency readiness checks separate from process liveness when service integrations land.
