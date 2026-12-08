from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from nova_docintel.embedding_model import DEFAULT_CHUNK_SIZE

Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
DocumentId = Annotated[str, Field(pattern=r"^[A-Z0-9]+(?:-[A-Z0-9]+)*$")]
Version = Annotated[str, Field(pattern=r"^[0-9]+\.[0-9]+$")]
Label = Annotated[str, Field(min_length=1, max_length=250)]


class ConflictMetadata(BaseModel):
    field: Literal["maintenance_interval"]
    unit: Literal["simulation cycles"]
    reported_value: int = Field(gt=0)
    canonical_value: int = Field(gt=0)
    conflicts_with: Label

    @model_validator(mode="after")
    def check_conflicting_values(self) -> "ConflictMetadata":
        if self.reported_value == self.canonical_value:
            raise ValueError("conflict values must differ")
        return self


class DocumentMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artifact_id: Label
    document_id: DocumentId
    file: Label
    title: Label
    document_type: Literal[
        "equipment_manual", "maintenance", "quality_policy", "incident_report", "operating_procedure"
    ]
    machine_id: DocumentId
    version: Version
    department: Label
    classification: Literal["Synthetic training data"]
    effective_date: date
    authorized_roles: list[Label] = Field(min_length=1)
    status: Literal["current", "superseded", "issued"]
    supersedes: Label | None = None
    intentional_conflict: ConflictMetadata | None = None
    fixture_reference: Label
    page_count: int = Field(gt=0)
    sha256: Digest

    @model_validator(mode="after")
    def check_identity(self) -> "DocumentMetadata":
        if self.artifact_id != f"{self.document_id}-v{self.version}":
            raise ValueError("artifact_id must combine document_id and version")
        if self.file != f"{self.artifact_id}.pdf":
            raise ValueError("file must be the artifact ID with a .pdf extension")
        if self.supersedes:
            predecessor = self.supersedes.removeprefix(f"{self.document_id}-v")
            parts = predecessor.split(".")
            if (
                len(parts) != 2 or not all(part.isascii() and part.isdecimal() for part in parts)
                or tuple(map(int, parts)) >= tuple(map(int, self.version.split(".")))
            ):
                raise ValueError("supersedes must identify an earlier version of this document")
        return self


class CorpusManifest(BaseModel):
    schema_version: Literal[1]
    corpus_version: Label
    company: Literal["Nova Manufacturing"]
    fictional: Literal[True]
    document_count: int = Field(ge=0)
    documents: list[Any]

    @model_validator(mode="after")
    def check_count(self) -> "CorpusManifest":
        if self.document_count != len(self.documents):
            raise ValueError("document_count does not match the number of records")
        return self


class ChunkSettings(BaseModel):
    model_config = ConfigDict(frozen=True)

    strategy: Literal["fixed", "recursive"] = "recursive"
    chunk_size: int = Field(default=DEFAULT_CHUNK_SIZE, gt=0)
    overlap: int = Field(default=50, ge=0)

    @model_validator(mode="after")
    def check_overlap(self) -> "ChunkSettings":
        if self.overlap >= self.chunk_size:
            raise ValueError("overlap must be smaller than chunk size")
        return self
