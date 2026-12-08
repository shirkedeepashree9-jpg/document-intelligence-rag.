# Data

Nova Manufacturing is fictional. Only project-authored synthetic samples belong in this repository. Keep generated indexes and local databases under the ignored `data/local/` directory.

The [fact registry](fact_registry.json) is the source for machine specifications, simulated fault codes, maintenance schedules, and operating policies. The [generated corpus](synthetic/) contains 24 two-page PDFs covering six machines. Every page carries a fictional-data disclaimer.

The [manifest](synthetic/manifest.json) records each PDF's metadata, page count, and SHA-256 hash. A document ID identifies a document family. The artifact ID adds the version and identifies a single PDF. The `supersedes` field links a current maintenance schedule to its predecessor. The `intentional_conflict` field records three test cases in which a document states a different interval from the current schedule for the same machine and effective date.

Run these commands from the repository root with the backend virtual environment set up.

```sh
backend/.venv/bin/python scripts/generate_documents.py
backend/.venv/bin/python scripts/generate_documents.py --output-dir /tmp/nova-corpus
(cd backend && .venv/bin/python -m pytest)
```

The default command refreshes the PDFs and manifest in `data/synthetic/`. The second command writes a separate copy. Update facts in the registry and rebuild the corpus when making changes.

For a fresh setup or if that interpreter is missing, follow the [README setup instructions](../README.md#run-locally).
