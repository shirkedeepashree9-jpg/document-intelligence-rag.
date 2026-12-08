"""Process-level HTTP and durable queue metrics without user or document labels."""

from collections.abc import Mapping

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

METHODS = frozenset({"GET", "POST", "DELETE", "HEAD", "OPTIONS", "PUT", "PATCH"})
OPERATIONS = ("upload", "delete")
JOB_STATES = ("queued", "running", "succeeded", "failed")


class Telemetry:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self.requests = Counter(
            "nova_http_requests",
            "Completed HTTP requests",
            ("route", "method", "status_class"),
            registry=self.registry,
        )
        self.duration = Histogram(
            "nova_http_request_duration_seconds",
            "HTTP lifetime through the last response frame",
            ("route", "method"),
            buckets=(
                0.005,
                0.01,
                0.025,
                0.05,
                0.1,
                0.25,
                0.5,
                1,
                2.5,
                5,
                10,
                25,
                45,
                90,
            ),
            registry=self.registry,
        )
        self.failures = Counter(
            "nova_http_failures",
            "Completed HTTP responses with a client or server error",
            ("route", "method", "status_class"),
            registry=self.registry,
        )
        self.generation_failures = Counter(
            "nova_generation_failures",
            "Invalid or failed local generation attempts",
            registry=self.registry,
        )
        self.jobs = Gauge(
            "nova_ingestion_jobs",
            "Current persistent document job counts by operation and state",
            ("operation", "status"),
            registry=self.registry,
        )

    def observe(
        self, route: str, method: str, status: int, elapsed_seconds: float
    ) -> None:
        status_class = f"{status // 100}xx"
        safe_method = method if method in METHODS else "OTHER"
        self.requests.labels(route, safe_method, status_class).inc()
        self.duration.labels(route, safe_method).observe(elapsed_seconds)
        if status >= 400:
            self.failures.labels(route, safe_method, status_class).inc()

    def render(self, counts: Mapping[tuple[str, str], int]) -> tuple[bytes, str]:
        for operation in OPERATIONS:
            for status in JOB_STATES:
                self.jobs.labels(operation, status).set(
                    counts.get((operation, status), 0)
                )
        return generate_latest(self.registry), CONTENT_TYPE_LATEST
