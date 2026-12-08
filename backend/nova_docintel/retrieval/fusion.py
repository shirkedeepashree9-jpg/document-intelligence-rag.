from collections import defaultdict
from collections.abc import Sequence
from math import isfinite


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[str]], constant: float = 60,
) -> list[tuple[str, float]]:
    """Fuse rank positions using 1 / (constant + one-based rank)."""
    if not isfinite(constant) or constant <= 0:
        raise ValueError("fusion constant must be positive and finite")
    scores: dict[str, float] = defaultdict(float)
    for ranking in rankings:
        for rank, chunk_id in enumerate(dict.fromkeys(ranking), start=1):
            scores[chunk_id] += 1 / (constant + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))
