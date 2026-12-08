import asyncio
from pathlib import Path
from secrets import token_urlsafe

import pytest
from prometheus_client.parser import text_string_to_metric_families
from pydantic import SecretStr

from nova_docintel.local_ollama import local_ollama_url
from nova_docintel.retrieval.snapshot import read_snapshot

from test_api_v1 import BASE, complete, headers, metadata, pdf, session, setup, upload


def test_private_metrics_job_status_and_request_correlation(tmp_path: Path) -> None:
    async def run() -> None:
        token = token_urlsafe(32)
        settings, runtime, _ = setup(tmp_path, metrics_token=SecretStr(token))
        actor = headers(settings, "admin")
        async with session(settings, runtime) as client:
            assert (await client.get("/metrics")).status_code == 401
            assert (await client.get("/metrics", headers=actor)).status_code == 401
            queued = await upload(
                client,
                actor,
                metadata("OBS-TEST"),
                pdf("Fictional Nova. Observable test upload."),
            )
            assert queued.status_code == 202
            job = await complete(client, actor, queued.headers["location"])
            assert (
                job["request_id"] == queued.headers["x-request-id"]
                and job["status"] == "succeeded"
            )
            response = await client.get(
                "/metrics", headers={"Authorization": f"Bearer {token}"}
            )
            assert (
                response.status_code == 200
                and "text/plain" in response.headers["content-type"]
            )
            series = {
                sample.name: []
                for family in text_string_to_metric_families(response.text)
                for sample in family.samples
            }
            for family in text_string_to_metric_families(response.text):
                for sample in family.samples:
                    series[sample.name].append(sample)
            assert any(
                item.labels
                == {
                    "route": f"{BASE}/documents",
                    "method": "POST",
                    "status_class": "2xx",
                }
                and item.value == 1
                for item in series["nova_http_requests_total"]
            )
            assert any(
                item.labels == {"route": f"{BASE}/documents", "method": "POST"}
                and item.value == 1
                for item in series["nova_http_request_duration_seconds_count"]
            )
            assert any(
                item.labels == {"operation": "upload", "status": "succeeded"}
                and item.value == 1
                for item in series["nova_ingestion_jobs"]
            )
            assert token not in response.text and job["request_id"] not in response.text

    asyncio.run(run())


def test_bootstrap_initializes_once_and_keeps_withdrawn_fixture_hidden(
    tmp_path: Path,
) -> None:
    settings, runtime, _ = setup(tmp_path)
    settings.corpus = Path(__file__).resolve().parents[2] / "data/synthetic"
    settings.bootstrap_corpus = True

    async def start() -> None:
        async with session(settings, runtime) as client:
            response = await client.get(f"{BASE}/health/ready")
            dependencies = response.json()["dependencies"]
            assert dependencies["sqlite"] and dependencies["qdrant"]
            assert (await client.get(f"{BASE}/health/live")).status_code == 200

    asyncio.run(start())
    assert len({chunk.artifact_id for chunk in read_snapshot(settings.db)}) == 24
    removed = "NOV-MNT-NVM-103-v2.0"
    with runtime.catalog.connect() as db, db:
        db.execute("INSERT INTO api_hidden VALUES (?)", (removed,))
        db.execute("DELETE FROM documents WHERE artifact_id=?", (removed,))
    asyncio.run(start())
    snapshot = read_snapshot(settings.db)
    assert len({chunk.artifact_id for chunk in snapshot}) == 23
    assert all(chunk.artifact_id != removed for chunk in snapshot)


@pytest.mark.parametrize(
    "endpoint",
    [
        "http://host.docker.internal:11434",
        "http://ollama:11434",
        "http://127.0.0.1:11434",
    ],
)
def test_accepts_approved_local_transport(endpoint: str) -> None:
    assert str(local_ollama_url(endpoint)) == endpoint


@pytest.mark.parametrize(
    "endpoint",
    [
        "https://ollama.com",
        "http://127.0.0.1.evil.test",
        "http://user@localhost",
        "http://localhost/path",
    ],
)
def test_rejects_nonlocal_or_ambiguous_transport(endpoint: str) -> None:
    with pytest.raises(ValueError):
        local_ollama_url(endpoint)
