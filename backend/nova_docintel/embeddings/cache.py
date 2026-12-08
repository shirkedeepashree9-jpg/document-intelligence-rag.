import json
import math
import sqlite3
from collections.abc import Sequence
from hashlib import sha256
from pathlib import Path

from .provider import EmbeddingProvider, Vector


def provider_key(provider: EmbeddingProvider) -> str:
    profile = (provider.model_id, provider.revision, provider.preprocessing, provider.dimension)
    return sha256(json.dumps(profile).encode()).hexdigest()


class CachedEmbeddings:
    def __init__(self, path: Path, provider: EmbeddingProvider, *, batch_size: int) -> None:
        if batch_size < 1:
            raise ValueError("batch size must be positive")
        path.parent.mkdir(parents=True, exist_ok=True)
        self.provider = provider
        self.batch_size = batch_size
        self.profile = provider_key(provider)
        self.db = sqlite3.connect(path, timeout=30)
        try:
            self.db.execute("""
                CREATE TABLE IF NOT EXISTS embeddings (
                    profile TEXT NOT NULL, text_hash TEXT NOT NULL, vector TEXT NOT NULL,
                    PRIMARY KEY (profile, text_hash)
                )
            """)
        except sqlite3.Error:
            self.db.close()
            raise

    def close(self) -> None:
        self.db.close()

    def encode(self, texts: Sequence[str]) -> list[Vector]:
        keys = [sha256(text.encode()).hexdigest() for text in texts]
        vectors: dict[str, Vector] = {}
        missing: dict[str, str] = {}
        for key, text in zip(keys, texts, strict=True):
            if key in vectors or key in missing:
                continue
            row = self.db.execute(
                "SELECT vector FROM embeddings WHERE profile = ? AND text_hash = ?", (self.profile, key)
            ).fetchone()
            if row:
                vectors[key] = self._validate(json.loads(row[0]))
            else:
                missing[key] = text

        if missing:
            generated = self.provider.embed(list(missing.values()), batch_size=self.batch_size)
            if len(generated) != len(missing):
                raise ValueError("embedding provider returned the wrong number of vectors")
            new_vectors = [(key, self._validate(vector)) for key, vector in zip(missing, generated, strict=True)]
            with self.db:
                self.db.executemany(
                    "INSERT OR IGNORE INTO embeddings VALUES (?, ?, ?)",
                    [(self.profile, key, json.dumps(vector, allow_nan=False)) for key, vector in new_vectors],
                )
            vectors.update(new_vectors)
        return [vectors[key] for key in keys]

    def _validate(self, vector: Vector) -> Vector:
        if (
            len(vector) != self.provider.dimension
            or not all(math.isfinite(value) for value in vector)
            or not math.isclose(math.hypot(*vector), 1.0, abs_tol=1e-5)
        ):
            raise ValueError("embedding must have the configured dimension and finite unit norm")
        return vector
