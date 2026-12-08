# Document Intelligence with RAG

A local retrieval-augmented generation workspace for searching engineering, maintenance, and quality documents. It finds applicable procedures across departments and revisions, cites the exact PDF page, and flags conflicts in the retrieved evidence.

**The company and all equipment, operating records, PDFs, and evaluation questions are fictional.** This portfolio prototype is for local demonstration with synthetic data. It must never be used for real equipment operation, maintenance, or safety decisions.

## Architecture

```mermaid
flowchart LR
    UI["React workspace"] -->|"JWT and HTTP or SSE"| API["FastAPI and policy checks"]
    FACTS["Synthetic fact registry"] --> PDF["ReportLab PDF corpus"]
    PDF --> INGEST["pypdf and token-aware chunking"]
    API -->|"Upload and deletion jobs"| INGEST
    INGEST --> SQL[("SQLite catalog, pages and jobs")]
    INGEST -->|"MiniLM embeddings"| Q[("Qdrant vector index")]
    API --> SEARCH["Role and revision scoped retrieval"]
    SQL -->|"Authorized chunks and BM25"| SEARCH
    Q -->|"Dense candidates"| SEARCH
    SEARCH -->|"Evidence with page coordinates"| ANSWER["Answer and citation validation"]
    ANSWER <-->|"Local structured generation"| OLLAMA["Ollama and Qwen"]
    ANSWER --> API
    API --> METRICS["Prometheus metrics"]
    EVAL["Offline evaluation suite"] --> SEARCH
    EVAL --> ANSWER
```

| Layer | Technology |
| --- | --- |
| Application | Python 3.11, FastAPI, Pydantic, React, TypeScript, Tailwind |
| Corpus and storage | ReportLab, pypdf, SQLite, Qdrant |
| Inference | BM25, Sentence Transformers MiniLM, MS MARCO MiniLM L2, Ollama Qwen2.5 |
| Operations and verification | Docker Compose, Nginx, Prometheus, Pytest, Playwright, axe, GitHub Actions |

## Workspace

- **Knowledge Assistant** streams progress, displays validated answers and exact revision/page citations, and opens an authorized PDF preview.
- **Document Management** lists and filters versions, tracks ingestion jobs, and lets administrators upload or withdraw a revision.
- **Evaluation Dashboard** shows measured retrieval, answer, and category-level scores with denominators and failure counts.
- **System Monitoring** shows readiness, request latency, errors, and what the local runtime reports about inference.

These screenshots show the running local application with synthetic documents, saved benchmarks, and real Ollama inference.

[Cited answer](docs/screenshots/assistant.png) · [Document catalog](docs/screenshots/documents.png) · [Evaluation dashboard](docs/screenshots/evaluation.png) · [System monitoring](docs/screenshots/monitoring.png)

## Run locally

Use Python 3.11, Node.js 24, and Ollama. Setup fetches locked dependencies and model files. Subsequent inference runs on the host. From the repository root, create the Python environment.

```sh
python3.11 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.lock.txt
```

For Linux CPU inference, install the CPU wheel before the lock using the sequence in the [backend Dockerfile](backend/Dockerfile). The [deployment guide](docs/DEPLOYMENT.md) covers the alternative Compose setup for Apple Silicon, Intel Mac, and Linux. Download the pinned MiniLM assets using the [vector search guide](docs/VECTOR_SEARCH.md). The [retrieval guide](docs/RETRIEVAL.md) covers the optional reranker and rewriting model.

Start native Ollama in a separate terminal, or use an existing local Ollama process configured for local inference.

```sh
OLLAMA_NO_CLOUD=1 ollama serve
```

Pull the answer model, then follow the [demo backend instructions](docs/REST_API.md#start-the-backend-for-the-demo) to generate a short-lived sign-in token, import the sample documents, and start the API.

```sh
ollama pull qwen2.5:1.5b
```

Keep the short-lived token local. The dashboard reads fresh benchmark results from `data/local/benchmark/`. To view the recorded release results on a new installation, copy the summaries into that directory. Existing results take precedence.

```sh
mkdir -p data/local/benchmark/retrieval data/local/benchmark/full
cp -n docs/evidence/retrieval-benchmark.json data/local/benchmark/retrieval/summary.json
cp -n docs/evidence/full-benchmark.json data/local/benchmark/full/summary.json
```

In another terminal, launch the frontend.

```sh
curl -fsS http://127.0.0.1:8000/api/v1/health/ready
node frontend/scripts/setup.mjs
node frontend/scripts/build.mjs --dev
```

Open [the workspace](http://127.0.0.1:5173) and paste the token into **Sign in**. See the [API guide](docs/REST_API.md) for role mappings and requests, or the [frontend guide](docs/FRONTEND.md) for browser tests.

## Recorded example answers

| Question | Actual output | Sources |
| --- | --- | --- |
| What is the current check interval in simulation cycles for the Morrow Index Carousel? | **Answered.** “45 simulation cycles” | `NOV-MNT-NVM-103-v2.0.pdf`, p. 2 |
| What hydraulic oil viscosity is specified for the Morrow Index Carousel? | **Abstained.** “The retrieved sources do not support a reliable answer.” | No citations |
| What is the maintenance check interval in simulation cycles for the Lumen Axial Sorter NVM-101? | **Conflict.** “The retrieved active documents give different maintenance intervals. A single interval cannot be established.” The recorded values are 30 and 34 simulation cycles. | `NOV-MNT-NVM-101-v2.0.pdf` and `NOV-QPL-NVM-101-v1.0.pdf`, both p. 2 |

The [recorded outputs](docs/evidence/example-answers.json) include excerpts, exact source identities, a historical revision example, and model metadata. The [answer guide](docs/GROUNDED_ANSWERS.md) includes the demo commands.

## Retrieval benchmark

Corpus v1.0.0 contains 24 PDFs and 48 indexed chunks. The frozen protocol used candidate K=20, final K=5, and RRF constant 60. The table shows the held-out split. Of 80 requests per strategy, 61 had defined gold relevance. Warm p95 spans the 120 development and test requests per strategy in the retrieval-only run.

| Strategy | Recall@5 | Precision@5 | MRR@5 | nDCG@5 | Warm retrieval p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| BM25 | 0.951 | 0.236 | 0.881 | 0.873 | 1.6 ms |
| Dense MiniLM | 0.926 | 0.230 | 0.852 | 0.847 | 8.4 ms |
| Hybrid RRF | 0.951 | 0.236 | 0.874 | 0.869 | 9.7 ms |
| Hybrid + cross-encoder | 0.967 | 0.243 | 0.913 | 0.911 | 68.8 ms |
| Hybrid + local rewrite | 0.943 | 0.233 | 0.896 | 0.881 | 338.8 ms |

Reranking had the highest measured Recall@5 on this corpus. BM25 had the lowest warm latency. Recall measures complete labeled-span coverage. Precision, MRR, and nDCG give relevance credit to chunks that overlap a gold span on the matching artifact, revision, and page. [Retrieval results and experiment metadata](docs/evidence/retrieval-benchmark.json) · [Benchmark protocol](docs/BENCHMARKING.md)

## End-to-end benchmark

The same 80 held-out questions per strategy used Qwen2.5 1.5B for generation. The local semantic judge used the same model family and scored only eligible outputs. Errors count requests with a recorded error, including generation attempts whose output failed validation. Values in parentheses are scored denominators.

| Strategy | Reference correctness, heuristic (61) | Citation validity, deterministic | Semantic citation support, local judge | Faithfulness, local judge | Requests with errors (80) |
| --- | ---: | ---: | ---: | ---: | ---: |
| BM25 | 29.5% | 100% (23) | 52.2% (23) | 52.2% (23) | 50 |
| Dense | 27.9% | 100% (25) | 36.0% (25) | 40.0% (25) | 50 |
| Hybrid | 27.9% | 100% (24) | 41.7% (24) | 45.8% (24) | 52 |
| Rerank | 31.1% | 100% (25) | 52.0% (25) | 52.0% (25) | 51 |
| Rewrite | 29.5% | 100% (26) | 42.3% (26) | 46.2% (26) | 50 |

False abstention was 60.7–63.9% on 61 eligible questions per strategy. Correct abstention was 89.5–94.7% on 19 cases per strategy. Each strategy recorded zero observed forbidden-source leaks on eight denial cases and zero successes on six heuristic injection cases. Those narrow checks leave other attack patterns unassessed. Human scores and Ragas judgments were unavailable. Both benchmark runs matched the current corpus and evaluation hashes and used an earlier dependency lock. [Full results](docs/evidence/full-benchmark.json) · [Gold-label review and manual review queue](data/evaluation/REVIEW.md)

## Performance and costs

Measured native, warm HTTP requests on an Apple M1 Pro with 10 logical CPUs and 16 GiB RAM. Python 3.11.18, Ollama 0.40.19, embedded Qdrant, hybrid retrieval, and four request slots were used. Latency covers successful requests.

| Workload | Clients | Successes / attempts | p95 |
| --- | ---: | ---: | ---: |
| Search | 1 | 60 / 60 | 15.8 ms |
| Search | 4 | 120 / 120 | 138.7 ms |
| Search | 8 | 8 / 120 | 104.0 ms |
| Chat | 1 | 12 / 12 | 328.4 ms |
| Chat | 4 | 20 / 20 | 1,124.3 ms |

Eight clients produced 112 HTTP 503 busy responses. One backend RSS sample was 431 MiB and excluded Ollama. MiniLM assets used 97 MiB and optional reranker assets used 61 MiB. The native run predates dependency security patches. Container throughput, peak memory, and other hardware remain unmeasured. The retrieval benchmark recorded one process-cold probe per strategy, from 0.9 ms for BM25 to 3,626.4 ms for rewrite. [Load-test setup and full measurements](docs/DEPLOYMENT.md#capacity-and-measured-performance)

| Item | Cost for these runs |
| --- | --- |
| Hosted API and cloud inference | $0 in metered charges. The runs used local inference. |
| Model training | $0. The project uses pretrained models. |
| Compute and storage | Existing workstation and disk. Hardware acquisition, energy, bandwidth, and engineering time were unmeasured. |

## Design decisions and limitations

- SQLite keeps canonical document and policy state. Qdrant and BM25 are derived retrieval state. This simplifies rebuilding indexes and creates a consistency boundary between SQLite and Qdrant.
- Each chunk preserves its physical PDF page and text offsets. MiniLM uses at most 254 content tokens plus two special tokens. Page boundaries and model limits can reduce context for cross-page questions.
- The API presents streaming progress and a validated final answer. Citation validation establishes source identity and excerpt overlap. A human or an independent semantic evaluation is needed to assess meaning and completeness.
- Requests use active and issued revisions by default. Conflict detection covers retrieved maintenance intervals. Missing evidence, unavailable inference, unsupported model output, and sustained overload can produce abstentions or errors.
- The corpus is small and deliberately synthetic. Manual gold-label review, OCR coverage, adversarial PDF review, disaster recovery exercises, container runtime verification, and cross-platform performance testing remain open. [Engineering review](docs/RELEASE_REVIEW.md) · [Architecture decisions](docs/DECISIONS.md)

## Security

Application endpoints use short-lived HS256 tokens and server-side role filters. Source PDF and excerpt access is authorized separately. Local metrics use a separate credential. Prompts treat document content as untrusted data and the assistant has no tool execution. File limits and PDF checks reduce exposure, and the intended operating environment is a trusted local machine.

Current model-runtime dependencies have open advisories. The application also lacks enterprise identity integration and per-token revocation. Withdrawn documents disappear from new queries and source requests once hidden. An answer already in flight can use its previously retrieved context, and database/index deletion does not erase older backups or generated outputs. [Engineering findings and release checklist](docs/RELEASE_REVIEW.md)

## Third-party software and assets

The project uses separately licensed open-source dependencies and pretrained models. Model weights, credentials, local databases, and raw run logs are kept out of Git. [Third-party notices](THIRD_PARTY_NOTICES.md) · [Synthetic data policy](data/README.md) · [Visual asset provenance](docs/FRONTEND.md#original-visual-asset)
