# Grounded answers

The answer CLI uses the same retrieval strategies and authorization filters as search. It rechecks the retrieved scope before creating a prompt, removes duplicate chunks, and assigns source IDs in retrieval order. Explicit Nova machine IDs restrict evidence to the corresponding machines. Requests default to active and issued documents. Pass `--version` to select an exact revision or `--include-history` to compare revisions.

## Local setup

Start Ollama locally with `OLLAMA_NO_CLOUD=1` and install the default [Qwen 2.5 1.5B model](https://ollama.com/library/qwen2.5:1.5b) once.

```sh
ollama pull qwen2.5:1.5b
(cd backend && .venv/bin/python -m nova_docintel.retrieval index)
```

Reindex an existing collection to add document titles, exact PDF filenames, machine IDs, and effective dates. The index reuses cached embeddings for unchanged source text. The answer provider accepts a locally installed model via `--llm-model` or `NOVA_LLM_MODEL`, and a local Ollama endpoint via `--ollama-url` or `NOVA_OLLAMA_URL`. It records the installed model digest when available.

## Demos

```sh
(cd backend && .venv/bin/python -m nova_docintel.retrieval answer 'What is the current check interval in simulation cycles for the Morrow Index Carousel?' --document-id NOV-MNT-NVM-103 --role 'Maintenance Planner')
(cd backend && .venv/bin/python -m nova_docintel.retrieval answer 'What hydraulic oil viscosity is specified for the Morrow Index Carousel?' --document-id NOV-MNT-NVM-103 --role 'Maintenance Planner')
(cd backend && .venv/bin/python -m nova_docintel.retrieval answer 'What is the maintenance check interval in simulation cycles for the Lumen Axial Sorter NVM-101?' --role 'Maintenance Planner' --role 'Quality Reviewer' --top-k 10)
```

The system instructions and JSON source data are passed to Ollama separately. The model returns an answer, citation IDs, and a status. Accepted answers contain only excerpts that match the cited text, allowing whitespace differences. The response maps each citation to the exact PDF, title, version, physical page, chunk, and original excerpts. Citation and excerpt checks establish provenance and textual overlap. Semantic grounding and answer completeness require separate evaluation.

Conflict detection currently covers maintenance interval statements present in the retrieved authorized evidence. It reports differing active intervals for the same machine and effective date, and distinguishes those conflicts from interval changes across explicitly requested historical revisions. It does not inspect sources outside the retrieval results or infer arbitrary semantic contradictions.

No eligible evidence, a valid model abstention, or output that still fails validation after retries produces a safe abstention. The default allows two attempts, with a configurable ceiling of three. Prompt size is bounded by bytes and whole chunks are selected within the budget. The response reports how many retrieved chunks were eligible and how many entered the prompt. Each attempt records prompt bytes and wall latency, plus token usage and generation timings when supplied by Ollama. [Ollama generate response fields](https://docs.ollama.com/api/generate)

```sh
(cd backend && .venv/bin/python -m pytest)
(cd backend && NOVA_TEST_OLLAMA=1 .venv/bin/python -m pytest tests/test_grounded_answers.py)
```
