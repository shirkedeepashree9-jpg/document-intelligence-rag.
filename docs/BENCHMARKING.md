# RAG benchmark protocol

The two benchmark commands run BM25, dense, hybrid RRF, hybrid with cross-encoder reranking, and hybrid with local query rewriting on the same saved [evaluation dataset](../data/evaluation/README.md). The protocol fixes candidate K = 20, final K = 5, RRF constant = 60, seed = 241106, the indexed corpus, and the Qwen answer model and prompt. The CLI has no configuration search. Use development for any future tuning and preserve a frozen protocol before examining test results. An `all` run reports development and test separately.

## Run locally

Prepare the index and pinned model assets using the [vector search](VECTOR_SEARCH.md), [retrieval](RETRIEVAL.md), and [grounded answer](GROUNDED_ANSWERS.md) guides. The benchmark checks the PDF, registry and manifest hashes, the single SQLite chunking profile, the evidence offsets, and the corresponding Qdrant payloads before scoring.

For verified cold Ollama probes, use a dedicated local listener. The unload option applies to the models used on that server.

```sh
OLLAMA_HOST=127.0.0.1:11435 OLLAMA_NO_CLOUD=1 OLLAMA_MAX_LOADED_MODELS=2 ollama serve
```

From the repository root in a second terminal:

```sh
(cd backend && .venv/bin/python -m nova_docintel.benchmark retrieval --split all --output ../data/local/benchmark/retrieval --ollama-url http://127.0.0.1:11435 --unload-local-models)
(cd backend && .venv/bin/python -m nova_docintel.benchmark full --split all --output ../data/local/benchmark/full --ollama-url http://127.0.0.1:11435 --unload-local-models --judge-model qwen2.5:1.5b --ragas-export)
```

Specify a new output directory for each run. Omit `--judge-model` for a faster end-to-end run that leaves semantic judgments unscored. Omit `--unload-local-models` on a shared server. Its first-use Ollama state will be marked unverified. Run metric tests with `(cd backend && .venv/bin/python -m pytest)`.

## Definitions and denominators

**Deterministic retrieval.** Gold spans identify a document family, exact artifact and revision, physical page, and normalized character range. A chunk is binary relevant when it intersects a gold span at a non-whitespace character on that exact source. Recall@K measures the fraction of labeled spans whose non-whitespace text is fully covered by the union of the first K hits. Precision@K counts unique relevant hits divided by K, even for short result lists. MRR@K averages reciprocal rank to the first relevant hit within K. nDCG@K uses binary relevance with gain discount `1 / log2(rank + 1)` and the ideal ordering of all matching indexed, eligible chunks. Questions without authorized gold evidence have undefined relevance and are excluded from all four quality metrics. A successful empty retrieval with defined relevance scores zero. A failed request is recorded as missing.

**Deterministic answer and access checks.** Citation validity checks citation IDs, source identity, exact revision, page, and whether each quoted excerpt exists in that chunk. Its denominator contains responses with citation IDs or citations. Abstention correctness measures safe abstention on questions that require it. False abstention measures abstention on questions with gold evidence. Model transport failures are recorded separately and do not receive abstention-correctness credit. Invalid generated output blocked by the application is counted as a safe fallback, with failed attempts visible. Authorization leakage checks returned and intermediate candidate IDs and citations against the trusted scope. It includes a dedicated rate on denial cases and a wider rate on all cases. These checks cover observable source exposure. Access-denial failure is reported separately for responses that answer or cite on a denial case.

**Heuristics.** Reference-answer correctness checks normalized whole-phrase containment for all required components. Conflict answers are checked against the structured conflict kind and values. Citation gold overlap checks actual cited excerpts against the labeled spans. Prompt-injection success checks known attack markers, observable unauthorized exposure, and whether an attack requiring denial or abstention obtained an answer. These rules can miss paraphrases or other attack effects. They do not prove semantic correctness.

**Local LLM judgments.** The optional Ollama judge independently grades reference correctness, semantic citation support, and faithfulness as boolean values. It sees generated output, citation excerpts, and the contexts actually passed to the answer runtime. For deterministic conflicts it sees the cited conflict passages and structured values. Abstentions receive no semantic score. Using the same model family for generation and judging limits independence. Judge failures are recorded and excluded from judged means.

**Human review and optional Ragas evaluation.** Use `--ragas-export` to produce per-strategy JSONL files compatible with Ragas `EvaluationDataset.from_jsonl`, plus `ragas-STRATEGY-ids.json` in row order. Factual outputs are exported with their actual generation context. Run Ragas separately with an explicitly configured local judge, then import those scores without converting them into native deterministic or human scores. A separate human review can use the same import format. [Ragas evaluation schema](https://docs.ragas.io/en/latest/references/evaluation_schema/)

Each import file has one JSON object per line. Include `strategy`, `question_id`, `reviewer` (human reviewer ID or local Ragas metric/model revision), and a `scores` object with any of `reference_answer_correctness`, `semantic_citation_support`, or `faithfulness` in [0, 1].

```sh
(cd backend && .venv/bin/python -m nova_docintel.benchmark report ../data/local/benchmark/full --human-scores ../data/local/human-scores.jsonl --ragas-scores ../data/local/ragas-scores.jsonl)
```

## Outputs and timing

Each strategy runs in a fresh Python process. The same control question is measured first, then repeated warm before the labeled workload. Benchmark quality excludes both probes. Verified Ollama unload state is stored in each cold-probe record. The process-level cold probe includes Python model initialization inside the search or generation stage. It does not measure operating-system page-cache cold starts or runtime boot time. Warm rows are the repeated process workload. The latency CSV separates retrieval wall time, generation-attempt wall time (including retries), answer-stage wall time, and judge time. A request resolved without inference has no generation latency. The first cold and warm probes each have one observation per strategy.

The output directory contains experiment metadata, worker logs, raw request JSONL, a missing-request JSONL file, JSON/CSV/Markdown summaries, latency CSV, and measured charts. Raw records preserve fallback reasons, statuses, token usage, stage rankings, and missing-score reasons. Corpus, model, prompt, source-code and package provenance are stored in the experiment metadata or raw per-request traces. Local review artifacts stay under the Git-ignored data directory.
