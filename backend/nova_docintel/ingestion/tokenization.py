from hashlib import sha256
from pathlib import Path

from tokenizers import Tokenizer

from nova_docintel.embedding_model import (
    MODEL_ID, MODEL_INPUT_LIMIT, MODEL_REVISION, SPECIAL_TOKENS, TOKENIZER_SHA256,
)


class TokenCounter:
    def __init__(self, tokenizer: Tokenizer, input_limit: int, identity: str) -> None:
        tokenizer.no_truncation()
        tokenizer.no_padding()
        self.tokenizer = tokenizer
        self.input_limit = input_limit
        self.identity = identity
        self.special_tokens = self.count("", special=True)

    @property
    def content_limit(self) -> int:
        return self.input_limit - self.special_tokens

    def count(self, text: str, *, special: bool = False) -> int:
        return len(self.tokenizer.encode(text, add_special_tokens=special).ids)

    def starts(self, text: str) -> list[int]:
        encoding = self.tokenizer.encode(text, add_special_tokens=False)
        return [start for start, end in encoding.offsets if start < end]


def load_tokenizer(path: Path) -> TokenCounter:
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != TOKENIZER_SHA256:
        raise ValueError("tokenizer JSON does not match the pinned MiniLM revision")
    counter = TokenCounter(Tokenizer.from_str(raw.decode()), MODEL_INPUT_LIMIT, f"{MODEL_ID}@{MODEL_REVISION}")
    if counter.special_tokens != SPECIAL_TOKENS:
        raise ValueError("MiniLM tokenizer must add exactly two special tokens")
    return counter
