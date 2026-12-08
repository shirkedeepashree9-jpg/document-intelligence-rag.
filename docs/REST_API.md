# Nova DocIntel REST API

The API exposes versioned routes under `/api/v1`. The [OpenAPI document](openapi.json) is also served at `/openapi.json`. Application endpoints require a signed bearer token, with liveness and readiness available to health probes. The private Prometheus endpoint uses a separate scrape credential.

## Start the backend for the demo

After installing the dependencies and downloading the models in the [local setup guide](../README.md#run-locally), run these commands from the repository root in the same terminal. Copy the printed token for the web app. On a fresh catalog, startup imports the bundled PDFs and builds the vector index.

```sh
export NOVA_JWT_SECRET="$(backend/.venv/bin/python -c 'from secrets import token_urlsafe; print(token_urlsafe(48))')"
(cd backend && .venv/bin/python -m nova_docintel.api token --subject local-demo --role admin)
(cd backend && NOVA_API_BOOTSTRAP_CORPUS=true .venv/bin/python -m uvicorn nova_docintel.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log --no-proxy-headers)
```

## Run locally

Prepare the corpus and models using the [vector search guide](VECTOR_SEARCH.md) and [answer guide](GROUNDED_ANSWERS.md). Install the current Python dependency lock into the existing virtual environment. From the repository root, run these commands in the same shell so the server and token issuer share the signing key:

```sh
backend/.venv/bin/python -m pip install -r backend/requirements.lock.txt
export NOVA_JWT_SECRET="$(backend/.venv/bin/python -c 'from secrets import token_urlsafe; print(token_urlsafe(48))')"
export NOVA_ADMIN_TOKEN="$(cd backend && .venv/bin/python -m nova_docintel.api token --subject local-admin --role admin)"
export NOVA_MAINT_TOKEN="$(cd backend && .venv/bin/python -m nova_docintel.api token --subject local-maintenance --role maintenance)"
(cd backend && exec .venv/bin/python -m uvicorn nova_docintel.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log --no-proxy-headers) &
export NOVA_API_PID=$!
export NOVA_API_BASE=http://127.0.0.1:8000/api/v1
```

The token command is for trusted local operators with the signing key. It issues 15-minute tokens by default, with a one-hour maximum. Verification pins HS256 and checks issuer, audience, signature, issue time, and expiration. Keep the signing key outside Git and share it with the API process through the environment. A missing key leaves protected routes unavailable. Token issuance is outside the HTTP API.

Liveness is at `/api/v1/health/live`, with the original `/health` retained for the frontend. Readiness reports SQLite, Qdrant, embedding assets, installed local answer model, and authentication configuration. A failed readiness probe returns HTTP 503 with dependency statuses.
The authenticated `/api/v1/session` route returns the verified identity. `/api/v1/monitoring` serves aggregate request and model metrics for the current process. Health, identity, and monitoring probes are excluded from request totals.

```sh
curl -fsS "$NOVA_API_BASE/health/live"
curl -fsS "$NOVA_API_BASE/health/ready"
curl -fsS -H "Authorization: Bearer $NOVA_MAINT_TOKEN" "$NOVA_API_BASE/documents"
```

## Roles

The signed JWT role maps to the corpus's document roles on the server. Clients can request a version or strategy in search and chat. The request schema enforces the server-owned access scope.

| JWT role | Corpus roles | Additional route permissions |
| --- | --- | --- |
| admin | All seven corpus roles | Upload, delete, job status, evaluation reports |
| engineer | Training Engineer, Quality Reviewer, Incident Reviewer, Shift Coach | Evaluation reports |
| maintenance | Simulation Technician, Maintenance Planner | — |
| viewer | Simulation Operator | — |

Each read requires an intersection with the document's authorized roles. Listing, metadata, PDF, page excerpts, search, chat, and SSE apply the same catalog visibility rules. Inaccessible source IDs return 404. Retrieval defaults to active and issued revisions. Use `version` or `include_history` for historical searches within the caller's scope.

## Search, chat, and sources

The search response includes ranking scores and stages. Strategy names are `bm25`, `dense`, `hybrid`, `rerank`, and `rewrite`. Chat returns the validated answer, exact PDF citations, and generation metrics. SSE uses a `progress` event with provisional status followed by a `final` event with the validated response or an `error` event. Progress never includes model text or citations. A model abstention is a valid final response.

```sh
export NOVA_QUERY='{"query":"What is the current check interval in simulation cycles for the Morrow Index Carousel?","document_id":"NOV-MNT-NVM-103","strategy":"hybrid"}'
curl -fsS -H "Authorization: Bearer $NOVA_MAINT_TOKEN" -H 'Content-Type: application/json' --data "$NOVA_QUERY" "$NOVA_API_BASE/search"
curl -fsS -H "Authorization: Bearer $NOVA_MAINT_TOKEN" -H 'Content-Type: application/json' --data "$NOVA_QUERY" "$NOVA_API_BASE/chat"
curl -fsSN -H "Authorization: Bearer $NOVA_MAINT_TOKEN" -H 'Content-Type: application/json' --data "$NOVA_QUERY" "$NOVA_API_BASE/chat/stream"
curl -fsS -H "Authorization: Bearer $NOVA_MAINT_TOKEN" "$NOVA_API_BASE/documents/NOV-MNT-NVM-103-v2.0/pages/2?offset=0&length=500"
curl -fsS -H "Authorization: Bearer $NOVA_MAINT_TOKEN" "$NOVA_API_BASE/documents/NOV-MNT-NVM-103-v2.0/pdf" -o ./morrow-schedule.pdf
curl -fsS -H "Authorization: Bearer $NOVA_ADMIN_TOKEN" "$NOVA_API_BASE/evaluation/full"
```

PDFs are downloaded as attachments and checked against their recorded SHA-256. Page excerpts use physical, 1-based page numbers with Unicode character offsets. Evaluation endpoints serve measured summaries from the local benchmark output directory. Raw per-question benchmark traces are outside the REST API.

## Upload, track, and delete

Uploads require a fictional-data attestation and a first-page fictional disclaimer. The first request checks the PDF signature, encryption, structure, size, and page limit before queuing. Uploads with forms or page annotations are rejected. The uploaded filename is discarded. Nova derives the download filename from the validated ID and revision and stores uploaded bytes in SQLite. A duplicate artifact or PDF returns HTTP 409.

The example assumes `NOVA_DEMO_PDF` points to a new, locally authored fictional PDF.

```sh
curl -fsS -i -H "Authorization: Bearer $NOVA_ADMIN_TOKEN" \
  -F "file=@$NOVA_DEMO_PDF;type=application/pdf" \
  -F 'metadata={"document_id":"NOVA-API-DEMO","version":"1.0","title":"Fictional Nova API example","document_type":"maintenance","machine_id":"NVM-DEMO","department":"Reliability","effective_date":"2025-01-15","authorized_roles":["Maintenance Planner"],"synthetic":true}' \
  "$NOVA_API_BASE/documents"
curl -fsS -H "Authorization: Bearer $NOVA_ADMIN_TOKEN" "$NOVA_API_BASE/jobs/$NOVA_JOB_ID"
curl -fsS -i -X DELETE -H "Authorization: Bearer $NOVA_ADMIN_TOKEN" "$NOVA_API_BASE/documents/NOVA-API-DEMO-v1.0"
```

Upload and delete return HTTP 202 and a `Location` header. Set `NOVA_JOB_ID` to the identifier returned by the first command. SQLite persists queued, running, succeeded, and failed jobs. A single background worker picks up queued jobs and recovers interrupted running jobs on restart. Uploads become visible after indexing succeeds. Delete withdraws the revision immediately, then removes searchable chunks and uploaded bytes. Repeating a failed delete retries it. The original fixture PDFs remain part of the repository.

## Limits and operations

Default limits are 10 MiB and 100 pages per PDF, 30 queued or running jobs, four foreground work slots, 60 requests per minute per authenticated subject, and 180 requests per minute per IP. Request-body and foreground deadlines default to 15 and 45 seconds. A request that times out may still have work running in its slot. The worker and application recover queued state on restart. The deployment uses one API worker per SQLite catalog and local Qdrant path. An owner lock rejects overlapping API lifespans. Coordinate offline ingestion and reindexing with the running API.

Set explicit CORS origins through `NOVA_API_ALLOWED_ORIGINS`. The default allowlist is local Vite on port 5173. Remote deployment requires a TLS terminator and a trusted proxy configuration. Use the environment variables in [.env.example](../.env.example) to configure budgets. Request and job logs are structured JSON and omit credentials, query text, raw URLs, and PDF text. The response carries an `X-Request-ID` and failures use an `error` object with a stable code, safe message, and request ID. Dependency readiness uses its typed health response.

Generate the static reference and run tests:

```sh
(cd backend && .venv/bin/python -m nova_docintel.api openapi --output ../docs/openapi.json)
(cd backend && .venv/bin/python -m pytest)
```
