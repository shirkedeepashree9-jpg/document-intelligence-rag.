import json
import re
from bisect import bisect_left, bisect_right
from collections.abc import Iterator
from dataclasses import dataclass
from hashlib import sha256

from .models import ChunkSettings
from .pdf import Page
from .tokenization import TokenCounter

PARAGRAPH_BREAK = re.compile(r"\n[^\S\n]*\n(?:[^\S\n]*\n)*")
SENTENCE_BREAK = re.compile(r"""[.!?]["'”’)]*\s+""")
PIPELINE_VERSION = 2


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    page: int
    start: int
    end: int
    text: str
    token_count: int


class Chunker:
    def __init__(self, counter: TokenCounter, settings: ChunkSettings) -> None:
        if settings.chunk_size > counter.content_limit:
            raise ValueError(
                f"chunk_size {settings.chunk_size} exceeds the model's {counter.content_limit} "
                f"content-token limit ({counter.special_tokens} special tokens reserved)"
            )
        self.counter = counter
        self.settings = settings
        self.profile = json.dumps({
            "pipeline_version": PIPELINE_VERSION,
            "tokenizer": counter.identity,
            "model_input_limit": counter.input_limit,
            "special_tokens": counter.special_tokens,
            **settings.model_dump(),
        }, sort_keys=True)

    def split(self, page: Page, artifact_id: str, document_hash: str) -> Iterator[Chunk]:
        text = page.text
        if not text.strip():
            return

        starts = sorted(set(self.counter.starts(text)))
        # Include leading whitespace in token zero and trailing whitespace in the last span.
        boundaries = [0, *starts[1:], len(text)]
        last = len(boundaries) - 1
        if self.settings.strategy == "recursive":
            priorities = [
                sorted({bisect_left(boundaries, match.end()) for match in pattern.finditer(text)})
                for pattern in (PARAGRAPH_BREAK, SENTENCE_BREAK)
            ]
        else:
            priorities = []

        start = 0
        while start < last:
            ceiling = min(start + self.settings.chunk_size, last)
            end = ceiling
            if ceiling < last:
                floor = start + max(self.settings.overlap + 1, self.settings.chunk_size // 2)
                for preferred in priorities:
                    index = bisect_right(preferred, ceiling) - 1
                    if index >= 0 and preferred[index] >= floor:
                        end = preferred[index]
                        break

            while end > start:
                first, final = boundaries[start], boundaries[end]
                chunk_text = text[first:final]
                count = self.counter.count(chunk_text)
                input_count = self.counter.count(chunk_text, special=True)
                if count <= self.settings.chunk_size and input_count <= self.counter.input_limit:
                    break
                end -= 1
            if end == start:
                raise ValueError(f"cannot fit text at page {page.number}, offset {boundaries[start]}")

            identity = json.dumps([artifact_id, document_hash, self.profile, page.number, first, final])
            yield Chunk(sha256(identity.encode()).hexdigest(), page.number, first, final, chunk_text, count)
            if end == last:
                break
            start = max(start + 1, end - self.settings.overlap)
