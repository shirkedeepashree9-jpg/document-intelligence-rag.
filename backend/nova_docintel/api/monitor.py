from collections import Counter, deque
from datetime import datetime, timezone
from math import ceil
from statistics import median
from threading import Lock
from typing import Literal

from pydantic import BaseModel

from nova_docintel.answers.models import GroundedAnswer
from .telemetry import METHODS, Telemetry

PROBES = {"/metrics", "/health", "/api/v1/health/live", "/api/v1/health/ready", "/api/v1/monitoring", "/api/v1/session", "/openapi.json"}


class EndpointActivity(BaseModel):
    endpoint: str
    requests: int
    errors: int


class LatencySample(BaseModel):
    observed_at: datetime
    duration_ms: float
    status: int


class MonitoringSnapshot(BaseModel):
    scope: Literal["current_process"] = "current_process"
    started_at: datetime
    requests: int
    client_errors: int
    server_errors: int
    latency_sample_count: int
    p50_ms: float | None = None
    p95_ms: float | None = None
    endpoints: list[EndpointActivity]
    recent: list[LatencySample]
    generation_attempts: int
    generation_errors: int
    input_tokens: int | None
    output_tokens: int | None
    last_model: str | None


class Monitor:
    def __init__(self) -> None:
        self.lock = Lock()
        self.telemetry = Telemetry()
        self.started_at = datetime.now(timezone.utc)
        self.requests = self.client_errors = self.server_errors = 0
        self.endpoints: Counter[str] = Counter()
        self.errors: Counter[str] = Counter()
        self.recent: deque[LatencySample] = deque(maxlen=240)
        self.generation_attempts = self.generation_errors = 0
        self.input_tokens: int | None = None
        self.output_tokens: int | None = None
        self.last_model: str | None = None

    def request(self, method: str, route: str, status: int | None, duration_ms: float) -> None:
        if status is None or method == "OPTIONS" or route in PROBES:
            return
        method = method if method in METHODS else "OTHER"
        self.telemetry.observe(route, method, status, duration_ms / 1000)
        with self.lock:
            self.requests += 1
            self.client_errors += int(400 <= status < 500)
            self.server_errors += int(status >= 500)
            endpoint = f"{method} {route}"
            self.endpoints[endpoint] += 1
            if status >= 400:
                self.errors[endpoint] += 1
            self.recent.append(LatencySample(
                observed_at=datetime.now(timezone.utc), status=status, duration_ms=duration_ms,
            ))

    def answer(self, result: GroundedAnswer) -> None:
        if not result.attempts:
            return
        with self.lock:
            self.last_model = result.model
            for attempt in result.attempts:
                self.generation_attempts += 1
                if attempt.outcome not in {"answered", "abstained"}:
                    self.generation_errors += 1
                    self.telemetry.generation_failures.inc()
                if attempt.input_tokens is not None:
                    self.input_tokens = (self.input_tokens or 0) + attempt.input_tokens
                if attempt.output_tokens is not None:
                    self.output_tokens = (self.output_tokens or 0) + attempt.output_tokens

    def snapshot(self) -> MonitoringSnapshot:
        with self.lock:
            timings = sorted(sample.duration_ms for sample in self.recent)
            return MonitoringSnapshot(
                started_at=self.started_at, requests=self.requests, client_errors=self.client_errors,
                server_errors=self.server_errors, latency_sample_count=len(timings),
                p50_ms=median(timings) if timings else None,
                p95_ms=timings[ceil(.95 * len(timings)) - 1] if timings else None,
                endpoints=[EndpointActivity(endpoint=name, requests=count, errors=self.errors[name])
                           for name, count in self.endpoints.most_common()],
                recent=list(self.recent)[-36:], generation_attempts=self.generation_attempts,
                generation_errors=self.generation_errors, input_tokens=self.input_tokens,
                output_tokens=self.output_tokens, last_model=self.last_model,
            )
