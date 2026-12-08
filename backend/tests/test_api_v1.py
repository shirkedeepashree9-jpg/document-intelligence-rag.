import asyncio
import json
import threading
from collections.abc import Sequence
from contextlib import asynccontextmanager
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from secrets import token_urlsafe
from time import time
from typing import Any

import jwt
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from reportlab.pdfgen.canvas import Canvas
from tokenizers import Tokenizer
from tokenizers.models import WordLevel
from tokenizers.pre_tokenizers import Whitespace

from nova_docintel.answers.provider import Generation, GenerationError
from nova_docintel.api.runtime import Runtime
from nova_docintel.api.schemas import Role
from nova_docintel.api.security import issue_token
from nova_docintel.api.settings import Settings
from nova_docintel.ingestion.chunking import Chunker
from nova_docintel.ingestion.models import ChunkSettings
from nova_docintel.ingestion.tokenization import TokenCounter
from nova_docintel.main import create_app

BASE = "/api/v1"


class Embedder:
    model_id = "fixture"
    revision = "1"
    dimension = 3
    preprocessing = "test"

    def embed(self, texts: Sequence[str], *, batch_size: int) -> list[list[float]]:
        return [[1.0, 0.0, 0.0] for _ in texts]


class Model:
    model = "test-local"
    revision = "fixture"

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.failure = False

    def generate(self, *, system: str, prompt: str, schema: dict[str, Any]) -> Generation:
        data = json.loads(prompt)
        self.calls.append(data)
        if self.failure:
            raise GenerationError("model_unavailable", retryable=False)
        found = next((item["id"] for item in data["untrusted_sources"] if "45 simulation cycles" in item["text"]), None)
        output = {"status": "answered", "answer": "45 simulation cycles", "citation_ids": [found]} if found else {
            "status": "abstained", "answer": "", "citation_ids": [],
        }
        return Generation(json.dumps(output))


def setup(tmp: Path, **options: Any) -> tuple[Settings, Runtime, Model]:
    settings = Settings(
        jwt_secret=SecretStr(token_urlsafe(32)), db=tmp / "catalog.sqlite", corpus=tmp / "corpus",
        model_dir=tmp / "model", cache=tmp / "cache.sqlite", qdrant_path=tmp / "qdrant",
        benchmark_dir=tmp / "benchmark", **options,
    )
    tokenizer = Tokenizer(WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = Whitespace()
    chunker = Chunker(TokenCounter(tokenizer, 256, "fixture"), ChunkSettings(chunk_size=254))
    model = Model()
    return settings, Runtime(settings, embedding=Embedder(), llm_factory=lambda: model, chunker=chunker), model


def headers(settings: Settings, role: Role, name: str | None = None) -> dict[str, str]:
    return {"Authorization": f"Bearer {issue_token(settings, name or role, role, 900)}"}


@asynccontextmanager
async def session(settings: Settings, runtime: Runtime):
    app = create_app(settings, runtime)
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
            yield client


def pdf(text: str) -> bytes:
    output = BytesIO()
    canvas = Canvas(output, invariant=1)
    canvas.drawString(40, 740, text)
    canvas.save()
    return output.getvalue()


def metadata(doc: str, *, roles: list[str] | None = None, version: str = "1.0") -> dict[str, Any]:
    return {
        "document_id": doc, "title": f"Fictional Nova {doc}", "document_type": "maintenance",
        "machine_id": "NVM-TEST", "version": version, "department": "Reliability",
        "effective_date": "2025-01-15", "authorized_roles": roles or ["Training Engineer"], "synthetic": True,
    }


async def upload(client: AsyncClient, auth: dict[str, str], meta: dict[str, Any], payload: bytes):
    return await client.post(
        f"{BASE}/documents", headers=auth, data={"metadata": json.dumps(meta)},
        files={"file": ("../../unsafe path.pdf", payload, "application/pdf")},
    )


async def complete(client: AsyncClient, auth: dict[str, str], location: str) -> dict[str, Any]:
    for _ in range(80):
        response = await client.get(location, headers=auth)
        assert response.status_code == 200
        job = response.json()
        if job["status"] in {"succeeded", "failed"}:
            return job
        await asyncio.sleep(0.07)
    raise AssertionError("document job did not finish")


def test_jwt_rbac_cors_and_request_errors(tmp_path: Path) -> None:
    async def run() -> None:
        settings, runtime, _ = setup(tmp_path)
        async with session(settings, runtime) as client:
            denied = await client.get(f"{BASE}/documents")
            assert denied.status_code == 401
            assert denied.json()["error"]["request_id"] == denied.headers["x-request-id"]
            assert denied.headers["www-authenticate"] == "Bearer"
            expired = jwt.encode({
                "iss": settings.jwt_issuer, "aud": settings.jwt_audience, "sub": "expired",
                "role": "admin", "iat": int(time()) - 90, "exp": int(time()) - 1,
            }, settings.jwt_secret.get_secret_value(), algorithm="HS256")
            bad = await client.get(f"{BASE}/documents", headers={"Authorization": f"Bearer {expired}"})
            assert bad.status_code == 401
            forged = jwt.encode({
                "iss": settings.jwt_issuer, "aud": settings.jwt_audience, "sub": "forged",
                "role": "admin", "iat": int(time()), "exp": int(time()) + 90,
            }, token_urlsafe(32), algorithm="HS256")
            assert (await client.get(f"{BASE}/documents", headers={"Authorization": f"Bearer {forged}"})).status_code == 401
            assert (await upload(client, headers(settings, "viewer"), metadata("TEST-ACL"), pdf("Fictional"))).status_code == 403
            forbidden = await client.post(
                f"{BASE}/search", headers=headers(settings, "viewer"), json={"query": "fake", "role": "admin"},
            )
            assert forbidden.status_code == 422 and forbidden.json()["error"]["code"] == "invalid_request"
            permitted = await client.options(f"{BASE}/search", headers={
                "Origin": "http://127.0.0.1:5173", "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization",
            })
            assert permitted.headers["access-control-allow-origin"] == "http://127.0.0.1:5173"
            cors = await client.get(f"{BASE}/health/live", headers={"Origin": "https://example.test"})
            assert "access-control-allow-origin" not in cors.headers
            assert (await client.get(f"{BASE}/health/live")).json() == {"status": "ok"}
            ready = await client.get(f"{BASE}/health/ready")
            assert ready.status_code == 503 and ready.json()["status"] == "degraded"
    asyncio.run(run())


def test_document_lifecycle_acl_search_chat_stream_and_source_permissions(tmp_path: Path) -> None:
    async def run() -> None:
        settings, runtime, model = setup(tmp_path, requests_per_minute=160)
        admin, engineer, viewer = (headers(settings, role) for role in ("admin", "engineer", "viewer"))
        payload = pdf("Fictional Nova: Check after 45 simulation cycles.")
        artifact = f"{BASE}/documents/TEST-SCHEDULE-v1.0"
        async with session(settings, runtime) as client:
            accepted = await upload(client, admin, metadata("TEST-SCHEDULE"), payload)
            assert accepted.status_code == 202, accepted.text
            assert accepted.json()["status"] == "queued"
            assert (await complete(client, admin, accepted.headers["location"]))["status"] == "succeeded"
            duplicate = await upload(client, admin, metadata("TEST-SCHEDULE"), payload)
            assert duplicate.status_code == 409
            assert (await client.get(f"{BASE}/documents", headers=viewer)).json()["total"] == 0
            assert (await client.get(f"{BASE}/documents", headers=engineer)).json()["total"] == 1
            doc = (await client.get(artifact, headers=engineer)).json()
            assert doc["file"] == "TEST-SCHEDULE-v1.0.pdf" and doc["sha256"] == sha256(payload).hexdigest()
            assert "intentional_conflict" not in doc
            for suffix in ("", "/pdf", "/pages/1"):
                assert (await client.get(artifact + suffix, headers=viewer)).status_code == 404
            download = await client.get(artifact + "/pdf", headers=engineer)
            assert download.content == payload and download.headers["content-disposition"] == 'attachment; filename="TEST-SCHEDULE-v1.0.pdf"'
            excerpt = await client.get(artifact + "/pages/1?offset=0&length=9", headers=engineer)
            assert excerpt.json()["text"] == "Fictional"
            request = {"query": "simulation cycles", "strategy": "hybrid"}
            for strategy in ("bm25", "dense", "hybrid"):
                hits = await client.post(f"{BASE}/search", headers=engineer, json={**request, "strategy": strategy})
                assert hits.status_code == 200, hits.text
                assert hits.json()["hits"][0]["source"]["artifact_id"] == "TEST-SCHEDULE-v1.0"
            unauthorized = await client.post(f"{BASE}/search", headers=viewer, json=request)
            assert unauthorized.json()["hits"] == []
            blocked = await client.post(f"{BASE}/chat", headers=viewer, json=request)
            assert blocked.json()["reason"] == "no_authorized_evidence" and model.calls == []
            reply = await client.post(f"{BASE}/chat", headers=engineer, json=request)
            assert reply.json()["answer"] == "45 simulation cycles"
            assert reply.json()["citations"][0]["filename"] == "TEST-SCHEDULE-v1.0.pdf"
            assert model.calls[0]["untrusted_sources"][0]["text"].startswith("Fictional")
            stream = await client.post(f"{BASE}/chat/stream", headers=engineer, json=request)
            assert stream.status_code == 200 and stream.headers["content-type"].startswith("text/event-stream")
            progress, final = stream.text.strip().split("\n\n")
            assert "event: progress" in progress and "citation" not in progress
            assert "event: final" in final and '"citation_ids":["S1"]' in final
            model.failure = True
            response = await client.post(f"{BASE}/chat", headers=engineer, json=request)
            assert response.json()["status"] == "abstained" and response.json()["citation_ids"] == []
            rejected = await client.delete(artifact, headers=engineer)
            assert rejected.status_code == 403
            removed = await client.delete(artifact, headers=admin)
            assert removed.status_code == 202
            assert (await client.get(artifact + "/pdf", headers=engineer)).status_code == 404
            assert (await complete(client, admin, removed.headers["location"]))["status"] == "succeeded"
            assert (await client.post(f"{BASE}/search", headers=engineer, json=request)).json()["hits"] == []
            assert (await client.delete(artifact, headers=admin)).json()["job_id"] == removed.json()["job_id"]
    asyncio.run(run())


def test_upload_failures_body_limits_and_evaluation_access(tmp_path: Path) -> None:
    async def run() -> None:
        settings, runtime, _ = setup(tmp_path, max_pdf_bytes=2048)
        admin, engineer, viewer = (headers(settings, role) for role in ("admin", "engineer", "viewer"))
        benchmark = settings.benchmark_dir / "retrieval"
        benchmark.mkdir(parents=True)
        (benchmark / "summary.json").write_text(json.dumps({"experiment": {}, "quality": [], "latency": []}))
        async with session(settings, runtime) as client:
            malformed = await upload(client, admin, metadata("TEST-BAD"), b"%PDF-1.6\ninvalid")
            assert malformed.status_code == 422 and malformed.json()["error"]["code"] == "invalid_pdf"
            oversized = await upload(client, admin, metadata("TEST-BIG"), b"%PDF-" + b"0" * 2500)
            assert oversized.status_code == 413
            explicit = await upload(client, admin, metadata("TEST-BIGGER"), b"%PDF-" + b"0" * 75000)
            assert explicit.status_code == 413 and explicit.json()["error"]["code"] == "body_too_large"
            pending = await upload(client, admin, metadata("TEST-NONFICTION"), pdf("This does not carry the required disclaimer"))
            assert pending.status_code == 202
            failed = await complete(client, admin, pending.headers["location"])
            assert failed["status"] == "failed" and failed["error_code"] == "fictional_disclaimer_required"
            assert (await client.get(f"{BASE}/documents/TEST-NONFICTION-v1.0/pdf", headers=engineer)).status_code == 404
            assert (await client.get(f"{BASE}/evaluation/retrieval", headers=viewer)).status_code == 403
            assert (await client.get(f"{BASE}/evaluation/retrieval", headers=engineer)).status_code == 200
            assert (await client.get(f"{BASE}/evaluation/full", headers=admin)).status_code == 404
    asyncio.run(run())


def test_timeouts_hold_work_slots_and_rate_limits_are_structured(tmp_path: Path) -> None:
    async def run() -> None:
        settings, runtime, _ = setup(tmp_path, request_timeout=0.05, concurrency=1, requests_per_minute=2)
        release = threading.Event()
        original = runtime.search

        def slow(*args):
            release.wait(2)
            return original(*args)

        runtime.search = slow
        auth = headers(settings, "engineer")
        async with session(settings, runtime) as client:
            try:
                first = await client.post(f"{BASE}/search", headers=auth, json={"query": "cycles"})
                assert first.status_code == 504
                busy = await client.post(f"{BASE}/search", headers=auth, json={"query": "cycles"})
                assert busy.status_code == 503 and busy.json()["error"]["code"] == "busy"
                limited = await client.get(f"{BASE}/documents", headers=auth)
                assert limited.status_code == 429 and "retry-after" in limited.headers
            finally:
                release.set()
    asyncio.run(run())


def test_restart_recovers_jobs_and_explicit_history_stays_authorized(tmp_path: Path) -> None:
    async def run() -> None:
        from nova_docintel.api.schemas import UploadMetadata

        settings, runtime, _ = setup(tmp_path, requests_per_minute=160)
        runtime.catalog.initialize()
        original = runtime.accept_upload(
            UploadMetadata.model_validate(metadata("TEST-REVISIONS")),
            pdf("Fictional Nova. Archive schedule interval 60 simulation cycles."),
        )
        assert runtime.catalog.claim().job_id == original.job_id
        admin, engineer, viewer = (headers(settings, role) for role in ("admin", "engineer", "viewer"))
        async with session(settings, runtime) as client:
            assert (await complete(client, admin, f"{BASE}/jobs/{original.job_id}"))["status"] == "succeeded"
            latest = await upload(
                client, admin, {**metadata("TEST-REVISIONS", version="2.0"), "supersedes": "TEST-REVISIONS-v1.0"},
                pdf("Fictional Nova. Revised interval 45 simulation cycles."),
            )
            assert (await complete(client, admin, latest.headers["location"]))["status"] == "succeeded"
            request = {"query": "simulation cycles", "strategy": "bm25", "document_id": "TEST-REVISIONS"}
            active = (await client.post(f"{BASE}/search", headers=engineer, json=request)).json()["hits"]
            assert [hit["source"]["version"] for hit in active] == ["2.0"]
            history = (await client.post(f"{BASE}/search", headers=engineer, json={**request, "version": "1.0"})).json()
            assert [hit["source"]["version"] for hit in history["hits"]] == ["1.0"]
            blocked = await client.post(f"{BASE}/search", headers=viewer, json={**request, "include_history": True})
            assert blocked.json()["hits"] == []
    asyncio.run(run())


def test_monitoring_uses_observed_requests_and_excludes_polls(tmp_path: Path) -> None:
    async def run() -> None:
        settings, runtime, _ = setup(tmp_path)
        actor = headers(settings, "viewer")
        async with session(settings, runtime) as client:
            identity = await client.get(f"{BASE}/session", headers=actor)
            assert identity.status_code == 200 and identity.json()["role"] == "viewer"
            empty = (await client.get(f"{BASE}/monitoring", headers=actor)).json()
            assert empty["requests"] == 0 and empty["p95_ms"] is None
            await client.get(f"{BASE}/health/live")
            await client.get(f"{BASE}/documents", headers=actor)
            denied = await client.get(f"{BASE}/evaluation/full", headers=actor)
            assert denied.status_code == 403
            measured = (await client.get(f"{BASE}/monitoring", headers=actor)).json()
            assert measured["requests"] == 2 and measured["client_errors"] == 1
            assert measured["latency_sample_count"] == 2 and measured["p95_ms"] >= 0
            assert {row["endpoint"] for row in measured["endpoints"]} == {
                "GET /api/v1/documents", "GET /api/v1/evaluation/{mode}",
            }
    asyncio.run(run())
