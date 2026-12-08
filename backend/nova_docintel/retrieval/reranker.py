from collections.abc import Sequence
from functools import cache
from hashlib import file_digest
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from sentence_transformers import CrossEncoder

MODEL_ID = "cross-encoder/ms-marco-MiniLM-L2-v2"
MODEL_REVISION = "1b5cd67b15209f24824c50370e0397743aa9b787"
WEIGHTS_SHA256 = "88f11fa671e11c53b5cfe88bb6594139ec4991eaf8cf6a10bd61c9abbc4f691a"
TOKENIZER_SHA256 = (
    "d241a60d5e8f04cc1b2b3e9ef7a4921b"
    "27bf526d9f6050ab90f9267a1f9e5c66"
)
INPUT_LIMIT = 512
LOAD_LOCK = Lock()


class Reranker(Protocol):
    model_revision: str

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        ...


@cache
def _load_encoder(path: Path) -> "CrossEncoder":
    from sentence_transformers import CrossEncoder

    for filename, expected in (("model.safetensors", WEIGHTS_SHA256), ("tokenizer.json", TOKENIZER_SHA256)):
        with (path / filename).open("rb") as asset:
            if file_digest(asset, "sha256").hexdigest() != expected:
                raise ValueError(f"{filename} does not match the pinned MS MARCO revision")
    return CrossEncoder(
        str(path), max_length=INPUT_LIMIT, device="cpu", local_files_only=True, trust_remote_code=False,
        model_kwargs={"use_safetensors": True},
    )


class CrossEncoderReranker:
    model_revision = f"{MODEL_ID}@{MODEL_REVISION}"

    def __init__(self, path: Path, batch_size: int = 16) -> None:
        if batch_size < 1:
            raise ValueError("batch size must be positive")
        self.path = path.resolve()
        self.batch_size = batch_size

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        from torch.nn import Identity

        if not passages:
            return []
        with LOAD_LOCK:
            model = _load_encoder(self.path)
        pairs = [(query, passage) for passage in passages]
        encoded = model.tokenizer(
            [question for question, _ in pairs], [passage for _, passage in pairs],
            add_special_tokens=True, truncation=False, verbose=False, return_length=True,
        )
        if any(length > INPUT_LIMIT for length in encoded["length"]):
            raise ValueError("cross-encoder query and passage exceed 512 tokens together")
        scores = model.predict(
            pairs, batch_size=self.batch_size, activation_fn=Identity(),
            convert_to_numpy=True, show_progress_bar=False,
        )
        return scores.tolist()
