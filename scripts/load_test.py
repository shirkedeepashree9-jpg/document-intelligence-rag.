"""Measure synthetic traffic against a loopback Nova API without retaining credentials."""

import argparse
import asyncio
import json
import math
import os
import platform
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from time import perf_counter

import httpx

QUESTION = "What is the current check interval in simulation cycles for the Morrow Index Carousel?"
FAMILY = "NOV-MNT-NVM-103"


def percentile(values: list[float], quantile: float) -> float | None:
    if not values:
        return None
    return sorted(values)[math.ceil(len(values) * quantile) - 1]


def validate_target(target: str) -> str:
    url = httpx.URL(target)
    if (
        url.scheme not in {"http", "https"}
        or url.host not in {"localhost", "127.0.0.1", "::1"}
        or url.userinfo
        or url.query
        or url.fragment
        or url.path not in ("", "/")
    ):
        raise ValueError("the load target must be an HTTP(S) loopback origin")
    return str(url)


async def measure(args: argparse.Namespace, credential: str) -> dict:
    target = validate_target(args.base_url)
    query = {
        "query": QUESTION,
        "document_id": FAMILY,
        "strategy": args.strategy,
        "top_k": 5,
    }
    records: list[dict] = []
    remaining = iter(range(1, args.requests + 1))
    headers = {"Authorization": f"Bearer {credential}"}
    limits = httpx.Limits(
        max_connections=args.users, max_keepalive_connections=args.users
    )
    timestamp = datetime.now(timezone.utc).isoformat()
    async with httpx.AsyncClient(
        base_url=target,
        headers=headers,
        timeout=args.timeout,
        limits=limits,
        trust_env=False,
    ) as client:

        async def sample(number: int) -> dict:
            start = perf_counter()
            try:
                response = await client.post(f"/api/v1/{args.endpoint}", json=query)
                elapsed = (perf_counter() - start) * 1000
                try:
                    body = response.json()
                    if response.is_success:
                        outcome = (
                            body["status"]
                            if args.endpoint == "chat"
                            else ("hits" if body["hits"] else "empty")
                        )
                    else:
                        outcome = body.get("error", {}).get("code", "http_error")
                except (TypeError, KeyError, ValueError):
                    outcome = "invalid_response"
                return {
                    "number": number,
                    "status": response.status_code,
                    "elapsed_ms": elapsed,
                    "outcome": outcome,
                    "request_id": response.headers.get("X-Request-ID"),
                }
            except httpx.HTTPError as error:
                return {
                    "number": number,
                    "status": None,
                    "elapsed_ms": (perf_counter() - start) * 1000,
                    "outcome": type(error).__name__,
                    "request_id": None,
                }

        warmup = [await sample(-index - 1) for index in range(args.warmup)]
        start = perf_counter()

        async def user() -> None:
            for number in remaining:
                records.append(await sample(number))

        await asyncio.gather(*(user() for _ in range(min(args.users, args.requests))))
        seconds = perf_counter() - start

    records.sort(key=lambda row: row["number"])
    good = [
        row
        for row in records
        if row["status"] == 200 and row["outcome"] != "invalid_response"
    ]
    success_latencies = [row["elapsed_ms"] for row in good]
    return {
        "started_at": timestamp,
        "target": target,
        "synthetic_document": FAMILY,
        "endpoint": args.endpoint,
        "strategy": args.strategy,
        "users": args.users,
        "requests": len(records),
        "successful": len(good),
        "failures": len(records) - len(good),
        "wall_seconds": seconds,
        "completed_per_second": len(records) / seconds,
        "successful_p50_ms": median(success_latencies) if success_latencies else None,
        "successful_p95_ms": percentile(success_latencies, 0.95),
        "statuses": dict(Counter(str(row["status"]) for row in records)),
        "outcomes": dict(Counter(row["outcome"] for row in records)),
        "client_platform": platform.platform(),
        "client_architecture": platform.machine(),
        "warmup": warmup,
        "samples": records,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    parser.add_argument(
        "--users", type=int, default=4, help="concurrent synthetic clients"
    )
    parser.add_argument("--requests", type=int, default=50)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--timeout", type=float, default=60)
    parser.add_argument("--endpoint", choices=("search", "chat"), default="search")
    parser.add_argument(
        "--strategy",
        choices=("bm25", "dense", "hybrid", "rerank", "rewrite"),
        default="hybrid",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if (
        not 1 <= args.users <= 128
        or not 1 <= args.requests <= 10000
        or not 0 <= args.warmup <= 20
        or not 0 < args.timeout <= 180
    ):
        parser.error(
            "use 1–128 users, 1–10000 requests, 0–20 warmups and a timeout in (0, 180]"
        )
    try:
        validate_target(args.base_url)
    except (ValueError, httpx.InvalidURL) as exc:
        parser.error(str(exc))
    credential = os.environ.get("NOVA_LOAD_TOKEN")
    if not credential:
        parser.error("NOVA_LOAD_TOKEN must contain a short-lived local bearer token")
    result = asyncio.run(measure(args, credential))
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2, allow_nan=False)
        file.write("\n")
    summary = {
        key: value for key, value in result.items() if key not in {"samples", "warmup"}
    }
    print(json.dumps(summary, indent=2))
    return int(bool(result["failures"]))


if __name__ == "__main__":
    raise SystemExit(main())
