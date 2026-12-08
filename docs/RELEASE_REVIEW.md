# Nova DocIntel release review

Review scope is the local source tree, deterministic corpus, saved benchmark evidence, and native application. The repository has an unborn `main` branch, an empty index, and no configured remote. It has local tool-created tree references and dangling tree objects. Publication awaits owner approval.

## Findings

| Priority | Finding | Release treatment |
| --- | --- | --- |
| High | **Open model-runtime advisories.** OSV reported 26 advisory entries across Sentence Transformers, PyTorch, and Transformers. The pinned versions were used for local inference. | Keep CI's advisory gate enabled. Validate compatible upgrades, rescan, and rerun benchmark and integration tests before offering a deployable package. |
| High | **End-to-end reliability is low.** Held-out heuristic correctness was 27.9–31.1%, false abstention was 60.7–63.9%, and 50–52 of 80 requests per strategy recorded errors. The local judge used the generator's model family. | Publish only with the measured failure profile. Keep the synthetic-only and industrial safety boundaries prominent. Have a separate reviewer assess semantic claims and gold labels. [Full benchmark](evidence/full-benchmark.json) |
| High for concurrent use | **Withdrawal takes effect for new authorization checks.** Chat gathers authorized evidence under the runtime lock, releases the lock, and generates from that snapshot. A concurrent withdrawal can occur before the response returns. SQLite backups, old answers, and already-downloaded PDFs retain their prior contents. | Document snapshot semantics. Recheck each final citation against current authorization if strict mid-request revocation becomes a requirement. [Answer path](../backend/nova_docintel/api/runtime.py#L94) · [Withdrawal transaction](../backend/nova_docintel/api/catalog.py#L163) |
| Medium | **The revision link is metadata.** Upload validates a named predecessor and records explicit status. It does not automatically promote the upload and retire the predecessor as a single transaction. Deleting a successor does not restore a predecessor automatically. | Document the supported revision workflow before extending this beyond the fixed synthetic corpus. [Upload path](../backend/nova_docintel/api/catalog.py#L130) · [Catalog write](../backend/nova_docintel/ingestion/storage.py#L75) |
| Medium | **Benchmark authorization differs from live API policy.** Offline eligibility matches document roles, classification, document scope, and revision. The API also supplies a live allowlist that hides withdrawals and incomplete jobs. Benchmark denial results do not cover the full API lifecycle. | Keep offline metrics and API lifecycle tests visible. A future benchmark can use the actual API under lifecycle and concurrent mutation scenarios. [Benchmark eligibility](../backend/nova_docintel/benchmark/metrics.py#L25) · [Live scope](../backend/nova_docintel/api/runtime.py#L71) |
| Medium | **Stream errors can follow HTTP 200.** Once SSE progress starts, timeout or capacity failures arrive as SSE error events. HTTP-status Prometheus counters alone can undercount these failures. | Inspect client outcomes alongside request metrics. Add a dedicated stream outcome counter before using dashboard errors as an operational SLO. [Streaming endpoint](../backend/nova_docintel/api/routes.py#L153) |
| Medium | **Container runtime remains unverified.** Compose schema validation passes. The host has no Docker daemon, and the GitHub workflow has not run. | Build and exercise both images, startup/health, model connectivity, SSE proxying, and volume persistence on Docker-enabled hosts. |
| Medium | **Prototype security controls have a limited trust boundary.** JWT issuance is local with a shared signing key, no per-token revocation, and no external identity provider. Same-process PDF parsing has basic file and interactive-content checks. Text instructions in PDFs still reach the model as evidence. | Use on a trusted local machine with synthetic uploads. Evaluate hostile PDF handling in an isolation boundary and test wider injection scenarios before expanding the trust boundary. |

## Engineering review

| Area | Reviewed evidence and limitations |
| --- | --- |
| Architecture and code quality | Typed schemas, a shared retrieval contract, interfaces for embeddings and answer models, and separate modules for catalog, ingestion, ranking, generation, and benchmarking. SQLite and Qdrant writes cross a storage boundary. The local queue and index synchronization assume one API worker. API catalog filtering materializes visible metadata in Python, and BM25 rebuild cost limits scale. |
| Tests and integration | Backend tests exercise PDF generation, parser failures, provenance, ranking, metric examples, auth, document lifecycle, streaming, source permission, bootstrap and metrics. The real MiniLM and Ollama tests ran locally. Browser tests use API fixtures and axe checks on selected desktop/mobile views. This review measured test results and did not calculate a line or branch coverage percentage. |
| Ranking and evaluation | Version, document/page and normalized evidence spans drive deterministic scoring. Retrieval metrics exclude cases with undefined relevance. Precision, MRR and nDCG depend on chunk overlap and therefore use the recorded fixed chunking profile for comparison. Missing judgments and counted errors are visible. Repeated benchmarking with a newer model stack needs a new run ID and provenance. |
| Citation traceability | Final output binds citation IDs to retrieved chunk IDs, PDF names, versions, physical pages and excerpt text. PDF access is authorized separately and checks SHA-256 integrity. Semantic support scoring remains distinct from structural validity. |
| RBAC and prompt handling | The API derives roles from signed tokens, applies artifact and role constraints before retrieval, and authorizes source reads independently. JSON prompt data, schema validation, excerpt matching and safe abstention reduce prompt-injection impact. The limited heuristic attack set cannot establish robustness. |
| Deletion and versioning | Revision IDs, content hashes and tombstones support deterministic identity and logical withdrawal. The background queue records status and protects pending uploads. Backups and issued output need a separate retention policy. Cross-store fault recovery and concurrent withdrawal require broader verification. |
| Corpus and benchmark provenance | The fact registry produces 24 fictional PDFs. Regeneration matched the PDFs, manifest, 120-question dataset, and review report byte for byte. The dataset review records 117 source spans and a pending manual verification queue. Published run summaries match current corpus and dataset hashes and record a prior dependency lock. |
| Licensing | Reviewed primary model cards identify Apache-2.0 for MiniLM, MS MARCO MiniLM L2, Qwen2.5 1.5B and Qwen2.5-Coder 1.5B. Checked key dependency notices and the generated banner's provenance. A complete transitive/container license inventory and review of packaged distribution terms remain open. [Third-party notices](../THIRD_PARTY_NOTICES.md) |
| Credentials and Git | Scanned publishable worktree files and the distinct referenced local tree snapshot with Gitleaks without finding any leaks. Runtime data, keys, model weights and caches are ignored. No commit history was available to scan. Agent tree references are local workspace state. Stage an explicit allowlist of release files and scan the first commit and target refs before publication. |
| Installation and operations | The current venv passed dependency consistency, and the locked frontend built with Node 24. Verified native app startup and readiness with a fresh temporary catalog, local MiniLM assets, and Ollama. A clean-checkout, full download-and-install run and Docker smoke tests on other platforms remain open. |
| Performance and cost | The measured M1 Pro run records warm HTTP and separate process-cold benchmark probes, bounded-concurrency saturation, and one backend RSS sample. Energy, peak memory, container throughput, and Intel/Linux performance remain unmeasured. No paid inference API or cloud infrastructure was used for the runs. |

## Verification record

| Check | Result |
| --- | --- |
| Backend Pytest with real local Ollama | 66 passed in 8.86 seconds on Apple Silicon. |
| Frontend production build, unit and browser tests | Build passed. Two unit tests and four browser tests passed, including their axe assertions. Browserslist emitted a stale data notice. |
| Corpus and evaluation reproducibility | 24 PDFs plus manifest matched byte for byte. Questions and review report matched byte for byte. |
| Ruff, packaging metadata, and OpenAPI | Global lint and scoped format checks passed. `pip check` passed. Regenerated OpenAPI matched the checked-in JSON. |
| Benchmark report replay | Quality, latency, category latency, and observed model revisions matched both recorded summaries when regenerated from the original local per-question results. |
| Live browser capture | Four PNGs from Chrome at 1440 × 1000 using a fresh temporary catalog, native FastAPI, embedded Qdrant, installed MiniLM, saved benchmark reports, and a real Ollama response. |
| Docker validation | Compose with the monitoring profile validated. The daemon was unavailable for builds or runtime tests. |
| Dependency advisories | OSV reported 26 advisory entries across three pinned Python model-runtime packages. The frontend and Ruff lockfiles had no reported entries in this scan. |
| Secret scanning | Gitleaks found no leaks in the candidate worktree or referenced tree snapshot. No Git commit or remote exists. |

## Publication checklist

- [x] Publish only project-authored synthetic PDFs and evaluation labels. Keep the fictional-company and industrial-safety boundaries visible.
- [x] Document model provenance, third-party notices, and known limitations. Leave model artifacts, raw runtime data, and credentials out of Git.
- [x] Record actual benchmark summaries, load measurements, and browser captures.
- [x] Run native tests, regenerate the synthetic artifacts, and verify the checked-in API contract.
- [ ] Resolve or explicitly disposition model-runtime advisories. Packaging remains gated by the dependency scan.
- [ ] Review the flagged gold labels and independently assess semantic quality, access-denial and prompt-injection cases.
- [ ] Verify a clean checkout and full Compose flow, including initialization, permissions, SSE, restart persistence, and backup restore. Exercise the documented target platforms before claiming support.
- [ ] Complete the transitive and image license inventory before redistributing packaged images.
- [ ] Stage the intended public files and scan the exact first commit and branch. Keep local agent refs outside the publication target.
- [ ] Obtain explicit owner approval for the repository destination and public publication before pushing.
