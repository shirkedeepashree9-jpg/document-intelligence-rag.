import os
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

ROOT = Path(__file__).resolve().parents[3]
LOCAL = ROOT / "data/local"


class Settings(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    jwt_secret: SecretStr | None = None
    metrics_token: SecretStr | None = None
    jwt_issuer: str = "nova-docintel"
    jwt_audience: str = "nova-api"
    db: Path = LOCAL / "ingestion.sqlite3"
    bootstrap_corpus: bool = False
    corpus: Path = ROOT / "data/synthetic"
    model_dir: Path = LOCAL / "minilm"
    reranker_dir: Path = LOCAL / "reranker"
    cache: Path = LOCAL / "embeddings.sqlite3"
    qdrant_path: Path = LOCAL / "qdrant"
    qdrant_url: str | None = None
    qdrant_api_key: SecretStr | None = None
    collection: str = "nova_minilm_v1"
    benchmark_dir: Path = LOCAL / "benchmark"
    ollama_url: str = "http://127.0.0.1:11434"
    llm_model: str = "qwen2.5:1.5b"
    allowed_origins: tuple[str, ...] = ("http://127.0.0.1:5173", "http://localhost:5173")
    max_pdf_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    max_pdf_pages: int = Field(default=100, ge=1, le=200)
    max_pending_jobs: int = Field(default=30, ge=1, le=1000)
    request_timeout: float = Field(default=45, gt=0, le=180)
    body_timeout: float = Field(default=15, gt=0, le=120)
    llm_timeout: float = Field(default=15, gt=0, le=60)
    concurrency: int = Field(default=4, ge=1, le=32)
    requests_per_minute: int = Field(default=60, ge=1, le=10000)
    ip_requests_per_minute: int = Field(default=180, ge=1, le=20000)

    @field_validator("jwt_secret", "metrics_token")
    @classmethod
    def validate_key(cls, key: SecretStr | None) -> SecretStr | None:
        if key is not None and len(key.get_secret_value().encode()) < 32:
            raise ValueError("API secrets must contain at least 32 bytes")
        return key

    @field_validator("allowed_origins")
    @classmethod
    def validate_origins(cls, origins: tuple[str, ...]) -> tuple[str, ...]:
        for origin in origins:
            url = urlsplit(origin)
            if (
                url.scheme not in {"http", "https"} or not url.hostname or url.path
                or url.query or url.fragment or url.username or "*" in origin
            ):
                raise ValueError("CORS origins must be explicit HTTP(S) origins")
        return origins

    @classmethod
    def from_env(cls) -> "Settings":
        names = {
            "NOVA_JWT_SECRET": "jwt_secret", "NOVA_JWT_ISSUER": "jwt_issuer", "NOVA_JWT_AUDIENCE": "jwt_audience",
            "NOVA_QDRANT_URL": "qdrant_url", "NOVA_QDRANT_API_KEY": "qdrant_api_key",
            "NOVA_OLLAMA_URL": "ollama_url", "NOVA_LLM_MODEL": "llm_model",
            "NOVA_API_DB": "db", "NOVA_API_QDRANT_PATH": "qdrant_path", "NOVA_API_COLLECTION": "collection",
            "NOVA_API_MAX_PDF_BYTES": "max_pdf_bytes", "NOVA_API_REQUEST_TIMEOUT": "request_timeout",
            "NOVA_API_RATE_LIMIT": "requests_per_minute", "NOVA_API_CONCURRENCY": "concurrency",
            "NOVA_API_IP_RATE_LIMIT": "ip_requests_per_minute", "NOVA_API_BODY_TIMEOUT": "body_timeout",
            "NOVA_API_LLM_TIMEOUT": "llm_timeout", "NOVA_API_MAX_PDF_PAGES": "max_pdf_pages",
            "NOVA_API_MAX_PENDING_JOBS": "max_pending_jobs", "NOVA_API_BENCHMARK_DIR": "benchmark_dir",
            "NOVA_API_MODEL_DIR": "model_dir", "NOVA_API_RERANKER_DIR": "reranker_dir",
            "NOVA_API_BOOTSTRAP_CORPUS": "bootstrap_corpus", "NOVA_API_CACHE": "cache", "NOVA_API_CORPUS": "corpus", "NOVA_METRICS_TOKEN": "metrics_token",
        }
        values = {field: os.environ[var] for var, field in names.items() if os.environ.get(var)}
        for field, variable in (("jwt_secret", "NOVA_JWT_SECRET_FILE"), ("metrics_token", "NOVA_METRICS_TOKEN_FILE")):
            if secret_file := os.environ.get(variable):
                if field in values:
                    raise ValueError(f"Configure the secret file or the environment value for {field}")
                values[field] = Path(secret_file).read_text(encoding="utf-8").strip()
        if "NOVA_API_ALLOWED_ORIGINS" in os.environ:
            values["allowed_origins"] = tuple(
                origin.strip() for origin in os.environ["NOVA_API_ALLOWED_ORIGINS"].split(",") if origin.strip()
            )
        return cls.model_validate(values)
