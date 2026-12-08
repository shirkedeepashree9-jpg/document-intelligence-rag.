from dataclasses import dataclass
from math import isfinite
from typing import Any, Protocol

import httpx
from pydantic import BaseModel, Field

from nova_docintel.local_ollama import local_ollama_url

DEFAULT_MODEL = "qwen2.5:1.5b"


@dataclass(frozen=True)
class Generation:
    text: str
    completed: bool = True
    input_tokens: int | None = None
    output_tokens: int | None = None
    generation_ms: float | None = None
    runtime_total_ms: float | None = None


class GenerationError(RuntimeError):
    def __init__(self, code: str, *, retryable: bool = True) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


class LLMProvider(Protocol):
    model: str
    revision: str | None

    def generate(self, *, system: str, prompt: str, schema: dict[str, Any]) -> Generation:
        ...


class OllamaResponse(BaseModel):
    response: str
    done: bool
    done_reason: str | None = None
    prompt_eval_count: int | None = Field(default=None, ge=0)
    eval_count: int | None = Field(default=None, ge=0)
    eval_duration: int | None = Field(default=None, ge=0)
    total_duration: int | None = Field(default=None, ge=0)


class LocalModel(BaseModel):
    name: str
    size: int = 0
    digest: str = ""
    details: dict[str, Any] = Field(default_factory=dict)
    remote_host: str | None = None
    remote_model: str | None = None


class ModelInventory(BaseModel):
    models: list[LocalModel]


class OllamaProvider:
    def __init__(
        self, model: str = DEFAULT_MODEL, *, base_url: str = "http://127.0.0.1:11434", timeout: float = 25,
    ) -> None:
        if not model.strip() or not isfinite(timeout) or timeout <= 0:
            raise ValueError("model and positive timeout are required")
        self.model = model if ":" in model.split("/")[-1] else f"{model}:latest"
        self.base_url = base_url
        self.timeout = timeout
        self.revision: str | None = None

    def _local_url(self) -> httpx.URL:
        try:
            return local_ollama_url(self.base_url)
        except ValueError as exc:
            raise GenerationError("invalid_local_endpoint", retryable=False) from exc

    def check_local_model(self) -> None:
        with httpx.Client(base_url=self._local_url(), timeout=self.timeout, trust_env=False) as client:
            self._verify_local_model(client)

    def generate(self, *, system: str, prompt: str, schema: dict[str, Any]) -> Generation:
        try:
            with httpx.Client(base_url=self._local_url(), timeout=self.timeout, trust_env=False) as client:
                if self.revision is None:
                    self._verify_local_model(client)
                result = client.post("/api/generate", json={
                    "model": self.model,
                    "system": system,
                    "prompt": prompt,
                    "format": schema,
                    "stream": False,
                    "keep_alive": "10m",
                    "options": {"temperature": 0, "seed": 241106, "num_ctx": 8192, "num_predict": 320},
                })
                result.raise_for_status()
                output = OllamaResponse.model_validate_json(result.content)
        except httpx.TimeoutException as exc:
            raise GenerationError("model_timeout") from exc
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise GenerationError("model_unavailable", retryable=False) from exc
            raise GenerationError("model_http_error", retryable=exc.response.status_code >= 500) from exc
        except httpx.HTTPError as exc:
            raise GenerationError("model_unavailable") from exc
        except (ValueError, KeyError, TypeError) as exc:
            raise GenerationError("invalid_runtime_response") from exc

        return Generation(
            text=output.response,
            completed=output.done and output.done_reason != "length",
            input_tokens=output.prompt_eval_count,
            output_tokens=output.eval_count,
            generation_ms=output.eval_duration / 1e6 if output.eval_duration is not None else None,
            runtime_total_ms=output.total_duration / 1e6 if output.total_duration is not None else None,
        )

    def _verify_local_model(self, client: httpx.Client) -> None:
        response = client.get("/api/tags")
        response.raise_for_status()
        for item in ModelInventory.model_validate_json(response.content).models:
            if item.name != self.model:
                continue
            if (
                item.size > 0 and item.digest
                and "cloud" not in self.model.split(":")[-1].casefold()
                and not item.remote_host and not item.remote_model
                and item.details.get("format") in {"gguf", "safetensors"}
            ):
                self.revision = item.digest
                return
        raise GenerationError("local_model_not_installed", retryable=False)
