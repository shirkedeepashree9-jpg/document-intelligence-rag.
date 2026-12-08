from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from nova_docintel.ingestion.models import DocumentId, DocumentMetadata, Label, Version
from nova_docintel.retrieval.contracts import Strategy

Role = Literal["admin", "engineer", "maintenance", "viewer"]
CorpusRole = Literal[
    "Simulation Technician", "Training Engineer", "Maintenance Planner", "Quality Reviewer",
    "Simulation Operator", "Shift Coach", "Incident Reviewer",
]
ROLE_SCOPES: dict[Role, frozenset[str]] = {
    "admin": frozenset({
        "Simulation Technician", "Training Engineer", "Maintenance Planner", "Quality Reviewer",
        "Simulation Operator", "Shift Coach", "Incident Reviewer",
    }),
    "engineer": frozenset({"Training Engineer", "Quality Reviewer", "Incident Reviewer", "Shift Coach"}),
    "maintenance": frozenset({"Simulation Technician", "Maintenance Planner"}),
    "viewer": frozenset({"Simulation Operator"}),
}
ArtifactId = Annotated[str, Field(pattern=r"^[A-Z0-9]+(?:-[A-Z0-9]+)*-v[0-9]+\.[0-9]+$", max_length=128)]


class Identity(BaseModel):
    sub: str = Field(min_length=1, max_length=128)
    role: Role
    iat: int
    exp: int


class UploadMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: DocumentId = Field(max_length=100)
    version: Version = Field(max_length=15)
    title: Label
    machine_id: DocumentId = Field(max_length=40)
    document_type: Literal["equipment_manual", "maintenance", "quality_policy", "incident_report", "operating_procedure"]
    department: Label
    effective_date: date
    authorized_roles: list[CorpusRole] = Field(min_length=1, max_length=7)
    status: Literal["current", "superseded", "issued"] = "current"
    supersedes: ArtifactId | None = None
    synthetic: Literal[True]


class JobRecord(BaseModel):
    job_id: str
    artifact_id: str
    operation: Literal["upload", "delete"]
    status: Literal["queued", "running", "succeeded", "failed"]
    created_at: str
    updated_at: str
    error_code: str | None = None
    request_id: str | None = None


class DocumentList(BaseModel):
    documents: list["PublicDocument"]
    total: int


class PublicDocument(BaseModel):
    artifact_id: str
    document_id: str
    file: str
    title: str
    document_type: str
    machine_id: str
    version: str
    department: str
    classification: str
    effective_date: date
    authorized_roles: list[str]
    status: Literal["current", "superseded", "issued"]
    page_count: int
    sha256: str

    @classmethod
    def from_metadata(cls, doc: DocumentMetadata) -> "PublicDocument":
        return cls.model_validate(doc, from_attributes=True)


class QueryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    query: str = Field(min_length=1, max_length=800)
    strategy: Strategy = "hybrid"
    top_k: int = Field(default=5, ge=1, le=10)
    document_id: DocumentId | None = Field(default=None, max_length=100)
    version: Version | None = Field(default=None, max_length=15)
    include_history: bool = False


class Excerpt(BaseModel):
    artifact_id: str
    document_id: str
    document_name: str
    version: str
    page_number: int
    text: str
    start_offset: int
    end_offset: int
    total_characters: int


class Readiness(BaseModel):
    status: Literal["ready", "degraded"]
    dependencies: dict[str, bool]


class BenchmarkResult(BaseModel):
    experiment: dict[str, Any]
    quality: list[dict[str, Any]]
    latency: list[dict[str, Any]]
    category_latency: list[dict[str, Any]] = Field(default_factory=list)


class Problem(BaseModel):
    code: str
    message: str
    request_id: str


class ErrorResponse(BaseModel):
    error: Problem
