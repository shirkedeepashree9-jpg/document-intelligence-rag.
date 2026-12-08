import json
from collections.abc import Sequence
from functools import cache
from hashlib import file_digest
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Protocol

from nova_docintel.embedding_model import (
    DIMENSION, MODEL_ID, MODEL_INPUT_LIMIT, MODEL_REVISION, TOKENIZER_SHA256, WEIGHTS_SHA256,
)

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

Vector = list[float]
MODEL_LOAD_LOCK = Lock()


class EmbeddingProvider(Protocol):
    model_id: str
    revision: str
    dimension: int
    preprocessing: str

    def embed(self, texts: Sequence[str], *, batch_size: int) -> list[Vector]:
        """Return one normalized vector per text, in input order."""
        ...


@cache
def _load_model(path: Path) -> "SentenceTransformer":
    from sentence_transformers import SentenceTransformer

    for filename, expected in (("tokenizer.json", TOKENIZER_SHA256), ("model.safetensors", WEIGHTS_SHA256)):
        with (path / filename).open("rb") as asset:
            if file_digest(asset, "sha256").hexdigest() != expected:
                raise ValueError(f"{filename} does not match the pinned MiniLM revision")
    model = SentenceTransformer(
        str(path), device="cpu", local_files_only=True, trust_remote_code=False,
        model_kwargs={"use_safetensors": True},
    )
    if model.max_seq_length != MODEL_INPUT_LIMIT or model.get_sentence_embedding_dimension() != DIMENSION:
        raise ValueError("MiniLM has unexpected model dimensions or input limit")
    return model


class MiniLMProvider:
    model_id = MODEL_ID
    revision = MODEL_REVISION
    dimension = DIMENSION
    preprocessing = json.dumps({
        "max_input_tokens": MODEL_INPUT_LIMIT,
        "normalization": "l2",
        "pipeline": "sentence-transformers-v1",
    }, sort_keys=True)

    def __init__(self, path: Path) -> None:
        self.path = path.resolve()

    def embed(self, texts: Sequence[str], *, batch_size: int) -> list[Vector]:
        if batch_size < 1:
            raise ValueError("batch size must be positive")
        if not texts:
            return []
        with MODEL_LOAD_LOCK:
            model = _load_model(self.path)
        vectors: list[Vector] = []
        for start in range(0, len(texts), batch_size):
            batch = list(texts[start:start + batch_size])
            encoded = model.tokenizer(batch, add_special_tokens=True, truncation=False, verbose=False)
            for index, ids in enumerate(encoded["input_ids"], start=start):
                if len(ids) > MODEL_INPUT_LIMIT:
                    raise ValueError(
                        f"input {index + 1} has {len(ids)} tokens (limit {MODEL_INPUT_LIMIT}); "
                        "re-ingest documents using the MiniLM tokenizer"
                    )
            result = model.encode(
                batch, batch_size=batch_size, normalize_embeddings=True, convert_to_numpy=True,
                show_progress_bar=False,
            )
            vectors.extend(result.tolist())
        return vectors
