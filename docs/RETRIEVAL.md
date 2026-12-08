# Retrieval strategies

The retrieval CLI reads the shared Qdrant collection built by the [vector indexing workflow](VECTOR_SEARCH.md). All five strategies use the same chunk IDs, source text, and role, classification, document, and version filters. The BM25 scorer uses the filtered collection payloads. Its tokenizer retains technical identifiers such as `NX-200` and `E-104` as single terms.

| CLI strategy | Candidate generation | Final ranking score |
| --- | --- | --- |
| `bm25` | Okapi BM25 | BM25 score |
| `dense` | MiniLM and Qdrant | Cosine similarity |
| `hybrid` | BM25 and dense | Reciprocal Rank Fusion |
| `rerank` | BM25 and dense, then RRF | MS MARCO cross-encoder logit |
| `rewrite` | BM25 and dense on the original query and any accepted rewrite | Reciprocal Rank Fusion |

Each initial ranking takes up to 20 candidates by default. Fusion sums `1 / (k + rank)` over one-based ranks, with a default `k` of 60. The reranker scores the fused candidate set. Query rewriting always keeps the original query's rankings. Its extra rankings are used only if the model returns a valid rewrite with exactly the original technical identifiers and numeric strings. A rejected or unavailable rewrite falls back to original-query hybrid retrieval.

## Local model setup

The embedding model and vector index follow the [vector search guide](VECTOR_SEARCH.md). The optional reranker uses the pinned [MS MARCO MiniLM L2 model](https://huggingface.co/cross-encoder/ms-marco-MiniLM-L2-v2/tree/1b5cd67b15209f24824c50370e0397743aa9b787). Download it once from the repository root.

```sh
mkdir -p data/local/reranker
nova_reranker_url='https://huggingface.co/cross-encoder/ms-marco-MiniLM-L2-v2/resolve/1b5cd67b15209f24824c50370e0397743aa9b787'
for nova_asset in config.json tokenizer.json tokenizer_config.json special_tokens_map.json vocab.txt model.safetensors; do
  curl -fL "$nova_reranker_url/$nova_asset" -o "data/local/reranker/$nova_asset" || break
done
```

The cross-encoder loads once per resolved directory per Python process. For rewriting, run Ollama locally with `OLLAMA_NO_CLOUD=1` and obtain `qwen2.5-coder:1.5b` using `ollama pull qwen2.5-coder:1.5b`. The client accepts local HTTP URLs for loopback or the documented container aliases and verifies the local model digest `d7372fd828518a4d38b1eb196c673c31a85f2ed302b3d1e406c4c2d1b64a0668`. If the local tag resolves to another digest, rewriting falls back. Ollama keeps the model warm for ten minutes after a request. [Ollama model](https://ollama.com/library/qwen2.5-coder:1.5b)

## Run and inspect traces

```sh
(cd backend && .venv/bin/python -m nova_docintel.retrieval search "Where should the maintenance interval check for the Morrow Index Carousel NVM-103 be recorded?" --strategy hybrid --role "Maintenance Planner" --candidate-k 20 --top-k 5 --fusion-constant 60)
```

The JSON result contains the original query, optional rewrite and fallback reason, filters, model revisions, final ranked sources, each stage's ranked candidates and raw scores, and latency in milliseconds. Use `--trace-file` to append structured results to a JSONL file. The API reports different score types for different stages. Compare scores within the same ranker and query. Latency can include model initialization when a CLI process starts cold.
