from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

SourceId = Annotated[str, Field(pattern=r"^S[1-9][0-9]*$")]


class ModelAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    status: Literal["answered", "abstained"]
    answer: str = Field(max_length=800)
    citation_ids: list[SourceId] = Field(max_length=3)


class Citation(BaseModel):
    source_id: SourceId
    document_id: str
    document_name: str
    filename: str
    version: str
    page_number: int
    chunk_id: str
    excerpts: list[str] = Field(min_length=1)


class EvidenceConflict(BaseModel):
    kind: Literal["active_conflict", "historical_difference"]
    machine_id: str
    field: Literal["maintenance_interval"] = "maintenance_interval"
    values: list[str]
    citation_ids: list[SourceId]


class Attempt(BaseModel):
    outcome: str
    wall_ms: float
    prompt_bytes: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    generation_ms: float | None = None
    runtime_total_ms: float | None = None


class GroundedAnswer(BaseModel):
    status: Literal["answered", "abstained", "conflict"]
    answer: str
    citation_ids: list[SourceId] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    conflicts: list[EvidenceConflict] = Field(default_factory=list)
    reason: str | None = None
    model: str
    model_revision: str | None = None
    evidence_count: int
    prompt_sources: int = 0
    attempts: list[Attempt] = Field(default_factory=list)
