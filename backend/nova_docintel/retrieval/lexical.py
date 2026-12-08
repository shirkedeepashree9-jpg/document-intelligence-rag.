import math
import re
from collections import Counter
from collections.abc import Sequence

from .contracts import ChunkSource

TOKEN = re.compile(r"[^\W_]+(?:[-._][^\W_]+)*")
DASHES = str.maketrans("‐‑‒–−", "-----")


def keyword_tokens(text: str) -> list[str]:
    return TOKEN.findall(text.translate(DASHES).casefold())


def bm25(query: str, sources: Sequence[ChunkSource], limit: int) -> list[tuple[ChunkSource, float]]:
    terms = set(keyword_tokens(query))
    if not terms:
        return []
    documents = [(source, Counter(keyword_tokens(source.text))) for source in sources]
    if not documents:
        return []
    lengths = [counts.total() for _, counts in documents]
    average_length = sum(lengths) / len(documents)
    if not average_length:
        return []

    k1, b = 1.5, 0.75
    idf = {}
    for term in sorted(terms):
        df = sum(term in counts for _, counts in documents)
        idf[term] = math.log1p((len(documents) - df + 0.5) / (df + 0.5))

    scores = []
    for (source, counts), length in zip(documents, lengths, strict=True):
        norm = k1 * (1 - b + b * length / average_length)
        score = sum(
            weight * counts[term] * (k1 + 1) / (counts[term] + norm)
            for term, weight in idf.items() if term in counts
        )
        if score > 0:
            scores.append((source, score))
    return sorted(scores, key=lambda match: (-match[1], match[0].chunk_id))[:limit]
