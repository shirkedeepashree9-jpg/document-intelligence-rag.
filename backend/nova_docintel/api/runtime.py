import json
import logging
import re
from contextlib import closing, contextmanager
from io import BytesIO
from pathlib import Path
from threading import RLock
from typing import Callable

from pypdf import PdfReader
from qdrant_client.http.exceptions import ApiException

from nova_docintel.answers.models import GroundedAnswer
from nova_docintel.answers.provider import LLMProvider, OllamaProvider
from nova_docintel.answers.service import GroundedAnswerService
from nova_docintel.embeddings.cache import CachedEmbeddings
from nova_docintel.embeddings.provider import EmbeddingProvider, MiniLMProvider
from nova_docintel.ingestion.chunking import Chunker
from nova_docintel.ingestion.models import ChunkSettings
from nova_docintel.ingestion.service import ingest_document
from nova_docintel.ingestion.tokenization import load_tokenizer
from nova_docintel.retrieval.contracts import AccessScope, SearchRequest, SearchResult
from nova_docintel.retrieval.dense import DenseIndex, connect_qdrant
from nova_docintel.retrieval.reranker import CrossEncoderReranker
from nova_docintel.retrieval.rewrite import OllamaRewriter
from nova_docintel.retrieval.snapshot import read_snapshot
from nova_docintel.retrieval.strategies import StrategyRetriever

from .catalog import Catalog
from .http import ApiError
from .schemas import BenchmarkResult, Identity, JobRecord, QueryRequest, ROLE_SCOPES, Readiness, UploadMetadata
from .settings import Settings

LOGGER = logging.getLogger("nova_docintel.api")


class Runtime:
    def __init__(
        self, settings: Settings, *, embedding: EmbeddingProvider | None = None,
        llm_factory: Callable[[], LLMProvider] | None = None, chunker: Chunker | None = None,
    ) -> None:
        self.settings = settings
        self.catalog = Catalog(settings.db, settings.corpus, settings.max_pending_jobs)
        self.lock = RLock()
        self.embedding = embedding or MiniLMProvider(settings.model_dir)
        self.llm_factory = llm_factory or (lambda: OllamaProvider(
            settings.llm_model, base_url=settings.ollama_url, timeout=settings.llm_timeout,
        ))
        self.chunker = chunker
        self.reranker = CrossEncoderReranker(settings.reranker_dir)
        self.rewriter = OllamaRewriter(settings.ollama_url)

    def _connect_qdrant(self):
        settings = self.settings
        key = settings.qdrant_api_key.get_secret_value() if settings.qdrant_api_key else None
        return connect_qdrant(settings.qdrant_path, settings.qdrant_url, key)

    @contextmanager
    def _index(self, *, create: bool = False):
        with (
            closing(CachedEmbeddings(self.settings.cache, self.embedding, batch_size=16)) as embeddings,
            closing(self._connect_qdrant()) as client,
        ):
            if not create and not client.collection_exists(self.settings.collection):
                raise ApiError(503, "index_unavailable", "The vector index is unavailable.")
            yield DenseIndex(client, self.settings.collection, embeddings)

    def _retriever(self, index: DenseIndex) -> StrategyRetriever:
        return StrategyRetriever(index, reranker=self.reranker, rewriter=self.rewriter)

    def _request(self, actor: Identity, query: QueryRequest) -> SearchRequest:
        return SearchRequest(
            **query.model_dump(), allowed_artifact_ids=self.catalog.allowed_ids(actor),
            access=AccessScope(roles=ROLE_SCOPES[actor.role], classifications={"Synthetic training data"}),
        )

    def search(self, actor: Identity, query: QueryRequest) -> SearchResult:
        with self.lock:
            request = self._request(actor, query)
            with self._index() as index:
                return self._search(self._retriever(index), request)

    @staticmethod
    def _search(retriever: StrategyRetriever, request: SearchRequest) -> SearchResult:
        try:
            return retriever.search(request)
        except ValueError as exc:
            if "tokens" in str(exc):
                raise ApiError(422, "query_token_limit", "The query exceeds a model token limit.") from None
            raise
        except (OSError, RuntimeError, ApiException):
            raise ApiError(503, "retrieval_unavailable", "A retrieval dependency is unavailable.") from None

    def answer(self, actor: Identity, query: QueryRequest) -> GroundedAnswer:
        with self.lock:
            request = self._request(actor, query)
            with self._index() as index:
                retriever = self._retriever(index)
                retrieved = self._search(retriever, request)
        return GroundedAnswerService(retriever, self.llm_factory()).answer_from_retrieval(request, retrieved)

    def accept_upload(self, upload: UploadMetadata, payload: bytes, request_id: str | None = None) -> JobRecord:
        if len(payload) > self.settings.max_pdf_bytes:
            raise ApiError(413, "pdf_too_large", "The PDF exceeds the configured size limit.")
        if not payload.startswith(b"%PDF-"):
            raise ApiError(422, "invalid_pdf", "A valid, unencrypted PDF is required.")
        try:
            reader = PdfReader(BytesIO(payload), strict=True)
            if reader.is_encrypted:
                raise ValueError("encrypted PDF")
            count = len(reader.pages)
            root = reader.root_object
            if count < 1 or any(key in root for key in ("/OpenAction", "/AA", "/AcroForm", "/Names")):
                raise ValueError("unsupported PDF content")
            if count > self.settings.max_pdf_pages:
                raise ApiError(413, "pdf_page_limit", "The PDF exceeds the configured page limit.")
            if any("/AA" in page or "/Annots" in page for page in reader.pages):
                raise ValueError("unsupported page annotations")
        except ApiError:
            raise
        except Exception:
            raise ApiError(422, "invalid_pdf", "A valid, unencrypted, non-interactive PDF is required.") from None
        return self.catalog.enqueue_upload(upload, payload, count, request_id)

    def run_job(self) -> bool:
        job = self.catalog.claim()
        if job is None:
            return False
        error = None
        try:
            with self.lock:
                if job.operation == "upload":
                    self._ingest(job.artifact_id)
                else:
                    self._delete(job.artifact_id)
        except ApiError as exc:
            error = exc.code
        except Exception as exc:
            error = "processing_failed"
            LOGGER.error(json.dumps({"event": "job_failure", "job_id": job.job_id, "request_id": job.request_id,
                                     "type": type(exc).__name__}))
        self.catalog.complete(job.job_id, error)
        LOGGER.info(json.dumps({"event": "job", "job_id": job.job_id, "status": "failed" if error else "succeeded",
                                "request_id": job.request_id, "error_code": error}))
        return True

    def _ingest(self, artifact_id: str) -> None:
        meta, payload = self.catalog.upload(artifact_id)
        if self.chunker is None:
            self.chunker = Chunker(load_tokenizer(self.settings.model_dir / "tokenizer.json"), ChunkSettings())
        try:
            with self.catalog.connect() as db, db:
                db.execute("BEGIN IMMEDIATE")
                ingest_document(db, "api-upload", meta, payload, self.chunker)
                verification = db.execute(
                    "SELECT normalized_text FROM pages WHERE artifact_id=? ORDER BY page_number LIMIT 1", (artifact_id,)
                ).fetchone()
                if verification is None or not re.search(r"\bfictional\b", verification[0], re.IGNORECASE):
                    raise ApiError(422, "fictional_disclaimer_required", "The first page must identify the PDF as fictional.")
        except ValueError:
            raise ApiError(422, "invalid_pdf_text", "The PDF does not contain usable text.") from None
        with self._index(create=True) as index:
            index.sync(read_snapshot(self.settings.db))

    def _delete(self, artifact_id: str) -> None:
        meta = None
        with self.catalog.connect() as db:
            row = db.execute("SELECT document_id, version FROM documents WHERE artifact_id=?", (artifact_id,)).fetchone()
            if row:
                meta = (row["document_id"], row["version"])
        with self._index(create=True) as index:
            if meta:
                index.delete_document(meta[0], version=meta[1])
            with self.catalog.connect() as db, db:
                db.execute("DELETE FROM documents WHERE artifact_id=?", (artifact_id,))
                db.execute("DELETE FROM api_uploads WHERE artifact_id=?", (artifact_id,))
            remaining = read_snapshot(self.settings.db)
            if remaining:
                index.sync(remaining)

    def readiness(self) -> Readiness:
        checks = {"authentication": self.settings.jwt_secret is not None}
        try:
            with self.catalog.connect() as db:
                db.execute("SELECT COUNT(*) FROM api_jobs").fetchone()
            checks["sqlite"] = True
        except Exception:
            checks["sqlite"] = False
        try:
            with self.lock, closing(self._connect_qdrant()) as client:
                checks["qdrant"] = client.collection_exists(self.settings.collection)
        except Exception:
            checks["qdrant"] = False
        checks["embedding_assets"] = all(
            (self.settings.model_dir / name).is_file() for name in ("config.json", "tokenizer.json", "model.safetensors")
        )
        try:
            provider = self.llm_factory()
            if isinstance(provider, OllamaProvider):
                provider.check_local_model()
            checks["ollama"] = True
        except Exception:
            checks["ollama"] = False
        return Readiness(status="ready" if all(checks.values()) else "degraded", dependencies=checks)

    def benchmark(self, mode: str) -> BenchmarkResult:
        path: Path = self.settings.benchmark_dir / mode / "summary.json"
        if not path.is_file():
            raise ApiError(404, "benchmark_not_found", "No summary is available for this benchmark mode.")
        return BenchmarkResult.model_validate_json(path.read_bytes())
