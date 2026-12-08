import re
from collections import Counter
from typing import Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field

from nova_docintel.local_ollama import local_ollama_url

MODEL_ID = "qwen2.5-coder:1.5b"
MODEL_REVISION = "d7372fd828518a4d38b1eb196c673c31a85f2ed302b3d1e406c4c2d1b64a0668"
TECHNICAL_SPAN = re.compile(
    r"(?<!\w)(?:[+±−-]?\d+(?:[.,]\d+)*(?:[%°][^\W_]*)?(?!\w|[-_./‐‑‒–][^\W_])|"
    r"[+±−-]?[^\W_]+(?:[-_./‐‑‒–][^\W_]+)*)(?!\w)"
)


class Rewriter(Protocol):
    model_revision: str

    def rewrite(self, query: str) -> str:
        ...


class RewriteError(ValueError):
    pass


class RewriteOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str = Field(min_length=1, max_length=512)


def protected_spans(query: str) -> Counter[str]:
    return Counter(span for span in TECHNICAL_SPAN.findall(query) if any(char.isdecimal() for char in span))


def validate_rewrite(original: str, candidate: str) -> str:
    output = candidate.strip()
    if not output or len(output) > 512 or "\n" in output or "\r" in output:
        raise RewriteError("rewrite must be a nonempty single-line query of at most 512 characters")
    if protected_spans(original) != protected_spans(output):
        raise RewriteError("rewrite changed a protected identifier or number")
    return output


class OllamaRewriter:
    model_revision = f"{MODEL_ID}@sha256:{MODEL_REVISION}"

    def __init__(self, base_url: str = "http://127.0.0.1:11434") -> None:
        self.base_url = base_url
        self._verified = False

    def rewrite(self, query: str) -> str:
        try:
            url = local_ollama_url(self.base_url)
            with httpx.Client(base_url=url, timeout=30, trust_env=False) as client:
                if not self._verified:
                    response = client.get("/api/tags")
                    response.raise_for_status()
                    if not any(
                        model["name"] == MODEL_ID and model["digest"].removeprefix("sha256:") == MODEL_REVISION
                        for model in response.json()["models"]
                    ):
                        raise RewriteError("the pinned Ollama model is unavailable locally")
                    self._verified = True
                response = client.post("/api/generate", json={
                    "model": MODEL_ID,
                    "system": (
                        "Rewrite the user input as one concise search query for fictional manufacturing documents. "
                        "Use alternative vocabulary where helpful. Preserve all technical identifiers and numeric "
                        "strings exactly as written, with the same frequency. Do not invent identifiers, numbers "
                        "or facts. Return only the query in the JSON schema."
                    ),
                    "prompt": query,
                    "format": RewriteOutput.model_json_schema(),
                    "stream": False,
                    "keep_alive": "10m",
                    "options": {"temperature": 0, "seed": 241106, "num_predict": 128},
                })
                response.raise_for_status()
                result = response.json()
                if not result.get("done") or result.get("done_reason") == "length":
                    raise RewriteError("Ollama did not complete the rewrite")
                return RewriteOutput.model_validate_json(result["response"]).query
        except RewriteError:
            raise
        except (httpx.HTTPError, httpx.InvalidURL, KeyError, TypeError, ValueError) as exc:
            raise RewriteError("local Ollama rewrite failed or returned invalid JSON") from exc
