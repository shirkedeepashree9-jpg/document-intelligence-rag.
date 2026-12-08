from typing import Annotated, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import ValidationError
from starlette.datastructures import UploadFile
from starlette.responses import JSONResponse, StreamingResponse

from nova_docintel.answers.models import GroundedAnswer
from nova_docintel.retrieval.contracts import SearchResult

from .http import ApiError, problem
from .monitor import MonitoringSnapshot
from .schemas import (
    ArtifactId, BenchmarkResult, DocumentList, ErrorResponse, Excerpt,
    Identity, JobRecord, PublicDocument, QueryRequest, Readiness, UploadMetadata,
)
from .security import Actor, Admin

ERRORS = {
    code: {"model": ErrorResponse, "description": message}
    for code, message in (
        (400, "Invalid request"), (401, "Invalid bearer authentication"), (403, "Role forbidden"),
        (404, "Resource unavailable"), (408, "Request body timed out"), (409, "Document conflict"),
        (413, "Request too large"), (415, "Unsupported content type"), (422, "Validation failure"),
        (429, "Rate limited"), (500, "Internal error"), (503, "Dependency or work capacity unavailable"),
        (504, "Operation timed out"),
    )
}
router = APIRouter(prefix="/api/v1", responses=ERRORS)


@router.get("/session", response_model=Identity, tags=["authentication"])
async def session(actor: Actor) -> Identity:
    return actor


@router.get("/monitoring", response_model=MonitoringSnapshot, tags=["health"])
async def monitoring(request: Request, actor: Actor) -> MonitoringSnapshot:
    return request.app.state.monitor.snapshot()


@router.get("/health/live", tags=["health"])
async def live() -> dict[Literal["status"], Literal["ok"]]:
    return {"status": "ok"}


@router.get("/health/ready", response_model=Readiness, responses={503: {"model": Readiness}}, tags=["health"])
async def ready(request: Request) -> Readiness | JSONResponse:
    result = await request.app.state.work.run(request.app.state.runtime.readiness)
    if result.status == "degraded":
        return JSONResponse(result.model_dump(), status_code=503)
    return result


@router.post(
    "/documents", status_code=202, response_model=JobRecord, tags=["documents"],
    openapi_extra={"requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
        "type": "object", "required": ["file", "metadata"], "properties": {
            "file": {"type": "string", "format": "binary"},
            "metadata": {"type": "string", "contentMediaType": "application/json",
                         "contentSchema": UploadMetadata.model_json_schema()},
        },
    }}}}},
)
async def upload_document(request: Request, actor: Admin, response: Response) -> JobRecord:
    """Accept an attested fictional PDF, validate its structure, and queue indexing."""
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "multipart/form-data":
        raise ApiError(415, "unsupported_media_type", "Send the PDF and metadata as multipart form data.")
    limit = request.app.state.settings.max_pdf_bytes
    async with request.form(max_files=1, max_fields=1, max_part_size=32 * 1024) as form:
        pdf, metadata = form.get("file"), form.get("metadata")
        if not isinstance(pdf, UploadFile) or not isinstance(metadata, str):
            raise ApiError(422, "invalid_upload", "A PDF file and JSON metadata are required.")
        if pdf.content_type not in {"application/pdf", "application/octet-stream"}:
            raise ApiError(415, "unsupported_media_type", "The uploaded file must be a PDF.")
        try:
            upload = UploadMetadata.model_validate_json(metadata)
        except ValidationError:
            raise ApiError(422, "invalid_metadata", "The upload metadata is invalid.") from None
        payload = await pdf.read(limit + 1)
    job = await request.app.state.work.run(
        request.app.state.runtime.accept_upload, upload, payload, request.state.request_id,
    )
    response.headers["Location"] = f"/api/v1/jobs/{job.job_id}"
    return job


@router.get("/documents", response_model=DocumentList, tags=["documents"])
async def list_documents(
    request: Request, actor: Actor, offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> DocumentList:
    return await request.app.state.work.run(request.app.state.runtime.catalog.list, actor, offset, limit)


@router.get("/documents/{artifact_id}", response_model=PublicDocument, tags=["documents"])
async def get_document(request: Request, actor: Actor, artifact_id: ArtifactId) -> PublicDocument:
    return await request.app.state.work.run(request.app.state.runtime.catalog.document, actor, artifact_id)


@router.delete("/documents/{artifact_id}", status_code=202, response_model=JobRecord, tags=["documents"])
async def delete_document(request: Request, actor: Admin, artifact_id: ArtifactId, response: Response) -> JobRecord:
    """Withdraw a revision from reads immediately and queue its removal from the index."""
    job = await request.app.state.work.run(
        request.app.state.runtime.catalog.enqueue_delete, artifact_id, request.state.request_id,
    )
    response.headers["Location"] = f"/api/v1/jobs/{job.job_id}"
    return job


@router.get("/jobs/{job_id}", response_model=JobRecord, tags=["documents"])
async def get_job(request: Request, actor: Admin, job_id: str) -> JobRecord:
    return await request.app.state.work.run(request.app.state.runtime.catalog.job, job_id)


@router.get("/documents/{artifact_id}/pdf", response_class=Response, tags=["sources"], responses={
    200: {"content": {"application/pdf": {"schema": {"type": "string", "format": "binary"}}}},
})
async def get_pdf(request: Request, actor: Actor, artifact_id: ArtifactId) -> Response:
    meta, payload = await request.app.state.work.run(request.app.state.runtime.catalog.source_pdf, actor, artifact_id)
    return Response(payload, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{meta.file}"',
    })


@router.get("/documents/{artifact_id}/pages/{page}", response_model=Excerpt, tags=["sources"])
async def get_excerpt(
    request: Request, actor: Actor, artifact_id: ArtifactId, page: int,
    offset: Annotated[int, Query(ge=0)] = 0, length: Annotated[int, Query(ge=1, le=20000)] = 5000,
) -> Excerpt:
    meta, source = await request.app.state.work.run(request.app.state.runtime.catalog.excerpt, actor, artifact_id, page)
    start = min(offset, len(source))
    end = min(start + length, len(source))
    return Excerpt(
        artifact_id=artifact_id, document_id=meta.document_id, document_name=meta.title,
        version=meta.version, page_number=page, text=source[start:end],
        start_offset=start, end_offset=end, total_characters=len(source),
    )


@router.post("/search", response_model=SearchResult, tags=["rag"])
async def search(request: Request, actor: Actor, body: QueryRequest) -> SearchResult:
    return await request.app.state.work.run(request.app.state.runtime.search, actor, body)


@router.post("/chat", response_model=GroundedAnswer, tags=["rag"])
async def chat(request: Request, actor: Actor, body: QueryRequest) -> GroundedAnswer:
    result = await request.app.state.work.run(request.app.state.runtime.answer, actor, body)
    request.app.state.monitor.answer(result)
    return result


@router.post("/chat/stream", response_class=StreamingResponse, tags=["rag"], responses={
    200: {"description": "Progress followed by a validated final answer or an error event.",
          "content": {"text/event-stream": {"schema": {"type": "string"}}}},
})
async def stream_chat(request: Request, actor: Actor, body: QueryRequest) -> StreamingResponse:
    async def events():
        yield 'event: progress\ndata: {"status":"processing","provisional":true}\n\n'
        try:
            result = await request.app.state.work.run(request.app.state.runtime.answer, actor, body)
        except ApiError as exc:
            detail = problem(exc, request.state.request_id)
            yield f"event: error\ndata: {detail.model_dump_json()}\n\n"
        except Exception:
            detail = problem(ApiError(503, "generation_unavailable", "Answer generation is unavailable."), request.state.request_id)
            yield f"event: error\ndata: {detail.model_dump_json()}\n\n"
        else:
            request.app.state.monitor.answer(result)
            yield f"event: final\ndata: {result.model_dump_json()}\n\n"

    return StreamingResponse(events(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})


@router.get("/evaluation/{mode}", response_model=BenchmarkResult, tags=["evaluation"])
async def evaluation(request: Request, actor: Actor, mode: Literal["retrieval", "full"]) -> BenchmarkResult:
    if actor.role not in {"admin", "engineer"}:
        raise ApiError(403, "role_forbidden", "Evaluation reports require the admin or engineer role.")
    return await request.app.state.work.run(request.app.state.runtime.benchmark, mode)
