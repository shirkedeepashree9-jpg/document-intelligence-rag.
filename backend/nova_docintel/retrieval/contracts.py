from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator

Strategy = Literal["bm25", "dense", "hybrid", "rerank", "rewrite"]


class ChunkSource(BaseModel):
    model_config = ConfigDict(frozen=True)

    document_id: str = Field(min_length=1)
    artifact_id: str = Field(min_length=1)
    chunk_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    document_status: Literal["current", "superseded", "issued"]
    page_number: int = Field(gt=0)
    text: str = Field(min_length=1)
    classification: str = Field(min_length=1)
    authorized_roles: list[str] = Field(min_length=1)
    title: str | None = None
    filename: str | None = None
    machine_id: str | None = None
    effective_date: str | None = None


class AccessScope(BaseModel):
    roles: frozenset[str]
    classifications: frozenset[str]


class SearchRequest(BaseModel):
    query: str = Field(min_length=1)
    access: AccessScope
    strategy: Strategy = "dense"
    top_k: int = Field(default=5, ge=1)
    candidate_k: int = Field(default=20, ge=1)
    fusion_constant: float = Field(default=60, gt=0, allow_inf_nan=False)
    document_id: str | None = None
    version: str | None = None
    include_history: bool = False
    allowed_artifact_ids: frozenset[str] | None = Field(default=None, exclude=True)

    @field_validator("query")
    @classmethod
    def require_words(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("query must contain text")
        return value


class CandidateScore(BaseModel):
    chunk_id: str
    document_id: str
    version: str
    page_number: int
    rank: int
    score: float


class SearchHit(BaseModel):
    source: ChunkSource
    rank: int
    score: float


class RetrievalStage(BaseModel):
    name: str
    latency_ms: float
    candidates: list[CandidateScore]


class RewriteTrace(BaseModel):
    status: Literal["applied", "unchanged", "fallback"]
    query: str | None = None
    reason: str | None = None
    latency_ms: float


class SearchResult(BaseModel):
    original_query: str
    strategy: Strategy
    top_k: int
    candidate_k: int
    fusion_constant: float
    document_id: str | None
    version: str | None
    include_history: bool
    roles: list[str]
    classifications: list[str]
    hits: list[SearchHit]
    stages: list[RetrievalStage]
    model_revisions: dict[str, str]
    rewrite: RewriteTrace | None = None
    latency_ms: float


class Retriever(Protocol):
    def search(self, request: SearchRequest) -> SearchResult:
        ...
