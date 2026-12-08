import asyncio

import pytest
from httpx import ASGITransport, AsyncClient, Response
from pydantic import ValidationError

from nova_docintel.api.health import HealthResponse
from nova_docintel.main import create_app


def test_health_endpoint() -> None:
    async def request_health() -> Response:
        transport = ASGITransport(app=create_app())
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.get("/health")

    response = asyncio.run(request_health())

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_schema_rejects_unknown_status() -> None:
    with pytest.raises(ValidationError):
        HealthResponse.model_validate({"status": "ready"})
