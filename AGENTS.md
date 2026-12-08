# Nova DocIntel contributor instructions

- Keep runtime execution local. Use Python 3.11 for the API and React with strict TypeScript for the frontend.
- Nova Manufacturing is fictional. Use only project-authored synthetic documents and operational records, visibly marked as fictional. Exclude confidential or real operational data and unlicensed assets.
- Keep secrets, databases, indexes, caches, and model weights out of version control. Use local configuration and document dependency and model licenses.
- Keep HTTP handlers thin and validate API boundaries with Pydantic. Define typed interfaces where the first use case needs a replaceable adapter.
- Keep `backend/requirements.lock.txt` current when Python dependencies change. Use the project virtual environment directly and run `.venv/bin/python -m pytest` from `backend/` before handing off backend changes. Use pip for Python environment setup.
- Record evaluation results only from reproducible runs. Include the corpus version, settings, and scoring procedure.
- Keep changes within the requested phase. Deploy or push only with explicit user permission.
