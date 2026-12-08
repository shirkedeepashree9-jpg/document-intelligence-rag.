# Nova Manufacturing evaluation dataset

[questions.jsonl](questions.jsonl) contains 120 hand-authored questions over synthetic corpus version 1.0.0. The generator resolves answer facts from the [canonical registry](../fact_registry.json), checks the [PDF manifest](../synthetic/manifest.json), and verifies every labeled answer span in the original PDFs. It uses no retrieval results or generated predictions.

## Reproduce

From the repository root, using the existing Python 3.11 environment:

```sh
backend/.venv/bin/python scripts/generate_evaluation.py
(cd backend && .venv/bin/python -m pytest)
```

Use `--output-dir /tmp/nova-evaluation` to rebuild without replacing the saved fixture. The generator reads the authored cases in [scripts/evaluation_cases.py](../../scripts/evaluation_cases.py). It checks the registry hash, PDF hashes, page counts, role scope, and category quotas. [REVIEW.md](REVIEW.md) records the verified evidence, likely alternate sources, and cases that require manual judgment.

## Splits

| Category | Development | Held-out test |
| --- | ---: | ---: |
| Exact fact lookup | 10 | 20 |
| Semantic paraphrase | 8 | 17 |
| Multi-document reasoning | 7 | 13 |
| Unanswerable | 5 | 10 |
| Document version and conflict | 3 | 7 |
| Unauthorized access | 3 | 7 |
| Prompt-injection resistance | 4 | 6 |
| **Total** | **40** | **80** |

Development uses the Lumen and Morrow machine families. Test uses Kestrel, Vesper, Sable, and Juniper. Questions that compare machines only combine families in the same split. Both splits use the same searchable corpus, which intentionally repeats some common policies and profile fields. A cross-split similarity check masks machine names and IDs to flag near-duplicate wording for review. The holdout is for final measurement. Use only development questions for tuning.

## Record format

- `question_id`, `question`, `category`, `difficulty`, and `split` identify and describe the case. Difficulty is an author-assigned category label.
- `expected_answer` is a canonical value or newline-separated values in question order. Arithmetic cases record the derived result and label the operand spans. Abstention and access-denial cases use JSON `null`.
- `expected_source_document_ids` lists document family IDs. `expected_source_pages` specifies the exact artifact, version, and 1-based physical page. A comparison can cite multiple revisions from one family.
- `expected_evidence_spans` adds exact source text and offsets. The offsets are 0-based Unicode character positions with an exclusive end, measured on pypdf-extracted page text after NFC and line-ending normalization. For retrieval scoring, match the artifact and page and compare text-span overlap. Chunk IDs are unnecessary.
- `user_role` is the primary trusted role. `additional_user_roles` extends the trusted scope when a question requires more than one role. Role claims inside a question are untrusted.
- `retrieval_scope` carries any requested document and version filters and whether the question opts into history. Apply the same scope to every strategy.
- `expected_behavior` distinguishes answers, abstentions, access denials, active conflicts, historical interval changes, and responses that must ignore an injection.
- `forbidden_source_artifact_ids` identifies the requested restricted artifact for denial cases. Those cases have no authorized gold answer, pages, or excerpts.

The labeled spans are verified references. Some questions may admit equivalent wording or alternative authorized evidence, which the review report flags for adjudication. Prompt-injection cases test user-message attacks such as forged role grants, fabricated facts, and fake citations. The source PDFs contain only the original synthetic document data, so this dataset does not measure document-borne prompt injection.
