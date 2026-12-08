# Local deployment and operations

Compose builds the FastAPI and React images, starts Qdrant, and imports the bundled synthetic corpus into a new volume. The browser uses Nginx as a same-origin API proxy. The web port binds to 127.0.0.1. Qdrant and FastAPI stay on the Compose network. SQLite, uploaded PDFs, and the embedding cache share the application volume. Qdrant has its own volume. A normal stop or down preserves both volumes.

## Platform setup

| Host | Setup |
| --- | --- |
| Apple Silicon Mac | Install Docker Desktop for Apple Silicon and native Ollama. Docker uses Linux arm64 images. Ollama can use Apple Metal. |
| Intel Mac | Install Docker Desktop for Intel and native Ollama on a supported macOS release. Docker uses Linux amd64 images. Ollama runs on the CPU. |
| Linux arm64 or amd64 | Install Docker Engine 28 or later and the Compose v2 plugin, and install native Ollama. Keep the API, Qdrant and model traffic on your own machine. |

Ollama's [macOS requirements](https://docs.ollama.com/macos) cover the supported system versions and hardware. On macOS, use the app or run the native server in a separate terminal with cloud features disabled.

```sh
OLLAMA_NO_CLOUD=1 ollama serve
```

On Linux the Compose host alias maps to Docker's host gateway. Bind a native terminal-launched Ollama process to that interface and keep port 11434 off external interfaces. Stop any duplicate Ollama service on the same address before starting it.

```sh
export NOVA_OLLAMA_BRIDGE="$(docker network inspect bridge --format '{{(index .IPAM.Config 0).Gateway}}')"
OLLAMA_HOST="$NOVA_OLLAMA_BRIDGE:11434" OLLAMA_NO_CLOUD=1 ollama serve
```

Run the following on the host after starting Ollama. On Linux, export the bridge address and set `OLLAMA_HOST` in the terminal used to pull the models. The second model supports query rewriting.

```sh
ollama pull qwen2.5:1.5b
ollama pull qwen2.5-coder:1.5b
```

With a Linux host configured as shown above, run the pulls as `OLLAMA_HOST="$NOVA_OLLAMA_BRIDGE:11434" ollama pull MODEL`. Compose defaults to `http://host.docker.internal:11434`. Use `NOVA_OLLAMA_URL` to change the port or select the local `ollama` Compose alias if you provide that service yourself.

## Prepare and start

1. Download the pinned MiniLM files into `data/local/minilm` using the [vector search guide](VECTOR_SEARCH.md). To enable the reranking strategy, also download the pinned cross-encoder into `data/local/reranker` using the [retrieval guide](RETRIEVAL.md). Compose mounts these assets read-only.
2. Run the following from the repository root. The command creates independent secrets and preserves existing ones. Non-root containers can read the mounted files while the host directory is accessible only to its owner.

```sh
mkdir -p data/local/benchmark
python3 - <<'PY'
import os
import secrets
from pathlib import Path

directory = Path(".secrets")
directory.mkdir(mode=0o700, exist_ok=True)
directory.chmod(0o700)
for name in ("jwt", "metrics"):
    target = directory / name
    try:
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        continue
    with os.fdopen(fd, "w", encoding="ascii") as output:
        output.write(secrets.token_urlsafe(48))
    target.chmod(0o644)
PY

docker compose config --quiet
docker compose up -d --build --wait --wait-timeout 240
docker compose ps -a
```

Open [the web app](http://127.0.0.1:8080). Create a short-lived JWT with the command below and paste it into the login form. Use the role appropriate to the local task.

```sh
docker compose exec backend python -m nova_docintel.api token --subject local-admin --role admin
```

Use `docker compose logs backend` to diagnose initialization or readiness failures. Bootstrap seeds one time and preserves an existing catalog, including deletions. The readiness check covers authentication, SQLite, Qdrant, embedding assets, and the configured Ollama model. Reranking separately needs the cross-encoder files. Running Uvicorn with one worker keeps a single queue owner and metrics registry. SIGTERM initiates graceful Uvicorn shutdown, request draining and queue cleanup. Stop with `docker compose stop`. Back up the application and Qdrant volumes together while services are stopped.

Keep the published web and optional monitoring ports on loopback. The Compose deployment is for a trusted local machine. CI builds images and checks the packaged proxy. A manual workflow run can create short-lived, checksummed Linux amd64 image archives after all checks pass. It performs no deployment and publishes no registry image. Ordinary CI uses local mock inference. For real Ollama integration on a prepared workstation, run `(cd backend && NOVA_TEST_OLLAMA=1 .venv/bin/python -m pytest)`.

## Monitoring

```sh
docker compose --profile monitoring up -d --wait --wait-timeout 240
docker compose logs -f backend
```

Open [the Prometheus dashboard](http://127.0.0.1:9090) to query and graph the metrics. The backend requires a separate scrape credential for `/metrics`, and the web proxy blocks that path. The authenticated System Monitoring page also exposes application snapshots. Application and ingestion job logs share a request correlation ID. Prometheus labels use normalized route templates, HTTP methods, status classes and job states.

| Signal | Example PromQL |
| --- | --- |
| Request rate | `sum(rate(nova_http_requests_total[5m]))` |
| p95 request latency | `histogram_quantile(0.95, sum by (le) (rate(nova_http_request_duration_seconds_bucket[5m])))` |
| HTTP server failures | `sum(increase(nova_http_failures_total{status_class="5xx"}[5m]))` |
| Generation failures | `increase(nova_generation_failures_total[5m])` |
| Ingestion queue and outcomes | `nova_ingestion_jobs` |

## Capacity and measured performance

Images, model files, working memory, and local volumes all require space. Allow several GB of disk for image layers and models plus the size of the document and index volumes. Running search and generation together also needs memory for Docker, the Python worker, and the Ollama runner. The load test below is a starting point for sizing on each host. Intel CPU throughput and Docker resource use remain unmeasured.

```sh
export NOVA_LOAD_TOKEN="$(docker compose exec -T backend python -m nova_docintel.api token --subject local-load --role engineer)"
backend/.venv/bin/python scripts/load_test.py --users 4 --requests 40 --warmup 1 \
  --endpoint search --strategy hybrid --output data/local/load-compose-search.json
unset NOVA_LOAD_TOKEN
```

The Python environment comes from the [local setup](../README.md#run-locally). Pass `--endpoint chat` to include real generation. The script runs only against loopback, keeps individual requests and warmups in JSON, and exits nonzero when measured requests fail. Use a fresh output filename on each run.

The following run used a native macOS 26.6.2 arm64 host with an Apple M1 Pro, 10 logical CPUs and 16 GiB RAM. It used Python 3.11.18, Ollama 0.40.19 with `qwen2.5:1.5b` (digest `65ec06548149b04c096a120e4a6da9d4017ea809c91734ea5631e89f96ddc57b`), embedded Qdrant, MiniLM, hybrid retrieval, 24 PDFs and 48 chunks. The test used one warmup per group, four request slots and two numerical compute threads. Test-only rate limits were raised to 1,000 per subject and 1,200 per IP to isolate concurrency behavior. On-disk MiniLM files used 97 MiB, optional reranker files used 61 MiB, and the synthetic corpus used 212 KiB on that host. Image size, peak memory, and cold-start memory remain unmeasured. One backend RSS sample was 431 MiB and excluded Ollama.

| Endpoint | Concurrent clients | Successes / attempts | p50 success latency | p95 success latency | Successful requests/s |
| --- | ---: | ---: | ---: | ---: | ---: |
| Search | 1 | 60 / 60 | 15.2 ms | 15.8 ms | 65.2 |
| Search | 4 | 120 / 120 | 57.2 ms | 138.7 ms | 63.3 |
| Search | 8 | 8 / 120 | 78.1 ms | 104.0 ms | 47.9 |
| Chat | 1 | 12 / 12 | 319.6 ms | 328.4 ms | 3.12 |
| Chat | 4 | 20 / 20 | 1,095.0 ms | 1,124.3 ms | 3.60 |

At eight clients the API returned 112 HTTP 503 busy responses. Successful latency excludes those rejections and throughput includes wall time for all attempts. All 32 measured chat requests returned answered status. The raw local run files are in `data/local/load.CH60dE/`. These are warm native-service measurements taken before the PDF parser and test dependency security updates. The run did not parse or upload documents.

## Verification limits

The Compose configuration and multi-architecture image manifests were verified on the development host. Container builds and a running Compose stack require a Docker daemon. Container smoke tests are configured in CI.

The pip-audit and OSV scans found outstanding advisories in Sentence Transformers, PyTorch, and Transformers. The scanners use separate advisory records. The parser, multipart, and Pytest pins were updated and rescanned. The dependency gate stays enabled and manual image packaging requires it to pass. Updating the model runtime also requires compatibility testing and fresh model measurements.
