"""Metrics with explicit binary chunk relevance and gold-span coverage."""

from dataclasses import dataclass
from math import log2
from collections.abc import Sequence

from nova_docintel.retrieval.contracts import ChunkSource, SearchRequest


@dataclass(frozen=True)
class Span:
    document_id: str
    artifact_id: str
    version: str
    page_number: int
    start_offset: int
    end_offset: int
    text: str

    @property
    def page(self) -> tuple[str, str, str, int]:
        return self.document_id, self.artifact_id, self.version, self.page_number


def eligible(source: ChunkSource, request: SearchRequest) -> bool:
    return (
        source.classification in request.access.classifications
        and bool(request.access.roles.intersection(source.authorized_roles))
        and (request.document_id is None or request.document_id == source.document_id)
        and (request.version is None or request.version == source.version)
        and (request.version is not None or request.include_history or source.document_status != "superseded")
    )


def overlaps(chunk: Span, gold: Span) -> bool:
    if chunk.page != gold.page:
        return False
    start, end = max(chunk.start_offset, gold.start_offset), min(chunk.end_offset, gold.end_offset)
    return end > start and bool(gold.text[start - gold.start_offset:end - gold.start_offset].strip())


def covered(gold: Span, chunks: Sequence[Span]) -> bool:
    ranges = sorted((chunk.start_offset, chunk.end_offset) for chunk in chunks if overlaps(chunk, gold))
    cursor = gold.start_offset
    for start, end in ranges:
        if start > cursor and gold.text[cursor - gold.start_offset:start - gold.start_offset].strip():
            return False
        cursor = max(cursor, end)
        if cursor >= gold.end_offset:
            return True
    return not gold.text[cursor - gold.start_offset:].strip()


def retrieval_metrics(
    ranked: Sequence[str], indexed: dict[str, Span], gold: Sequence[Span], k: int,
) -> dict[str, float] | None:
    if k < 1:
        raise ValueError("K must be positive")
    targets = list(dict.fromkeys(gold))
    if not targets:
        return None

    relevant = {key for key, chunk in indexed.items() if any(overlaps(chunk, target) for target in targets)}
    seen = set()
    binary = []
    retrieved = []
    for key in ranked[:k]:
        binary.append(key in relevant and key not in seen)
        if key in indexed and key not in seen:
            retrieved.append(indexed[key])
        seen.add(key)
    dcg = sum(1 / log2(rank + 1) for rank, gain in enumerate(binary, 1) if gain)
    ideal = sum(1 / log2(rank + 1) for rank in range(1, min(k, len(relevant)) + 1))
    first = next((rank for rank, gain in enumerate(binary, 1) if gain), None)
    return {
        "recall_at_k": sum(covered(target, retrieved) for target in targets) / len(targets),
        "precision_at_k": sum(binary) / k,
        "rr_at_k": 1 / first if first else 0.0,
        "ndcg_at_k": dcg / ideal if ideal else 0.0,
    }
