from collections.abc import Iterator, Sequence
from contextlib import closing
from pathlib import Path

import pytest

from nova_docintel.embeddings.cache import CachedEmbeddings
from nova_docintel.embeddings.provider import Vector
from nova_docintel.retrieval.contracts import AccessScope, ChunkSource, SearchRequest, Strategy
from nova_docintel.retrieval.dense import DenseIndex, connect_qdrant
from nova_docintel.retrieval.fusion import reciprocal_rank_fusion
from nova_docintel.retrieval.lexical import bm25, keyword_tokens
from nova_docintel.retrieval.rewrite import OllamaRewriter, RewriteError, validate_rewrite
from nova_docintel.retrieval.strategies import StrategyRetriever

ACCESS = AccessScope(roles={"Planner"}, classifications={"Synthetic training data"})
ALL: tuple[Strategy, ...] = ("bm25", "dense", "hybrid", "rerank", "rewrite")


class FixtureProvider:
    model_id = "fixture"
    revision = "rev-1"
    dimension = 2
    preprocessing = "test"

    def embed(self, texts: Sequence[str], *, batch_size: int) -> list[Vector]:
        return [[1.0, 0.0] if "NX-200" in text else [0.0, 1.0] for text in texts]


class FixtureReranker:
    model_revision = "fixture-reranker@1"

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        return [2.0 if "procedure" in passage else -1.0 for passage in passages]


class FixtureRewriter:
    model_revision = "fixture-rewriter@1"

    def __init__(self, result: str | None) -> None:
        self.result = result
        self.calls = 0

    def rewrite(self, query: str) -> str:
        self.calls += 1
        if self.result is None:
            raise RewriteError("local model unavailable")
        return self.result


def source(
    label: str, text: str, *, role: str = "Planner", document_status: str = "current",
    classification: str = "Synthetic training data", version: str = "2.0",
) -> ChunkSource:
    return ChunkSource.model_validate({
        "chunk_id": label, "document_id": "TEST-DOC", "artifact_id": f"TEST-DOC-v{version}",
        "version": version, "document_status": document_status, "page_number": 1,
        "text": text, "classification": classification, "authorized_roles": [role],
    })


@pytest.fixture
def index(tmp_path: Path) -> Iterator[DenseIndex]:
    with (
        closing(CachedEmbeddings(tmp_path / "vectors.sqlite3", FixtureProvider(), batch_size=2)) as embeddings,
        closing(connect_qdrant(tmp_path / "qdrant")) as client,
    ):
        index = DenseIndex(client, "strategies", embeddings)
        index.sync([
            source("primary", "NX-200 E-104 service"),
            source("second", "Maintenance procedure"),
            source("forbidden-role", "NX-200 E-104 exact", role="Other"),
            source("forbidden-class", "NX-200 E-104 exact", classification="Restricted"),
            source("old", "NX-200 E-104 historic", document_status="superseded", version="1.0"),
        ])
        yield index


def test_rrf_formula_duplicates_ties_and_empty() -> None:
    assert reciprocal_rank_fusion([], 20) == []
    result = reciprocal_rank_fusion([["b", "b", "a"], ["c", "a"]], 10)
    assert [key for key, _ in result] == ["a", "b", "c"]
    assert dict(result) == pytest.approx({"a": 2 / 12, "b": 1 / 11, "c": 1 / 11})
    with pytest.raises(ValueError):
        reciprocal_rank_fusion([["a"]], 0)


def test_bm25_preserves_exact_identifier_and_has_no_matches_for_unknown_terms() -> None:
    target = source("a", "NX-200 error E-104 at 2.5 mm")
    distractor = source("b", "NX-201 error E-105; 200 devices")
    assert keyword_tokens("NX‑200 E-104 2.5") == ["nx-200", "e-104", "2.5"]
    assert [chunk.chunk_id for chunk, _ in bm25("NX-200 E-104", [target, distractor], 20)] == ["a"]
    assert bm25("doesnotexist", [target, distractor], 20) == []
    assert bm25("NX-200", [], 20) == []


@pytest.mark.parametrize("strategy", ALL)
def test_all_strategies_share_access_and_version_filters(index: DenseIndex, strategy: Strategy) -> None:
    retriever = StrategyRetriever(
        index, reranker=FixtureReranker(), rewriter=FixtureRewriter("NX-200 E-104 maintenance"),
    )
    request = SearchRequest(query="NX-200 E-104 service", access=ACCESS, strategy=strategy)
    result = retriever.search(request)
    assert result.hits
    assert {hit.source.chunk_id for hit in result.hits} <= {"primary", "second"}
    for stage in result.stages:
        assert {candidate.chunk_id for candidate in stage.candidates} <= {"primary", "second"}
    assert [hit.rank for hit in result.hits] == list(range(1, len(result.hits) + 1))
    historical = retriever.search(request.model_copy(update={"version": "1.0"}))
    assert [hit.source.chunk_id for hit in historical.hits] == ["old"]
    missing = retriever.search(request.model_copy(update={"document_id": "OTHER"}))
    assert missing.hits == []


def test_rerank_and_candidate_limits(index: DenseIndex) -> None:
    retriever = StrategyRetriever(index, reranker=FixtureReranker())
    result = retriever.search(SearchRequest(
        query="NX-200 E-104 procedure", access=ACCESS, strategy="rerank", candidate_k=2, top_k=1,
    ))
    assert [stage.name for stage in result.stages] == ["bm25", "dense", "rrf", "cross_encoder"]
    assert all(len(stage.candidates) <= 2 for stage in result.stages[:2])
    [hit] = result.hits
    assert hit.source.chunk_id == "second" and hit.score == 2.0


@pytest.mark.parametrize("rewrite", [None, "NX-201 E-104 service", "NX-200 E-104 10 service"])
def test_failed_rewrite_matches_hybrid(index: DenseIndex, rewrite: str | None) -> None:
    request = SearchRequest(query="NX-200 E-104 service", access=ACCESS, strategy="rewrite")
    retriever = StrategyRetriever(index, rewriter=FixtureRewriter(rewrite))
    original = retriever.search(request.model_copy(update={"strategy": "hybrid"}))
    result = retriever.search(request)
    assert result.original_query == request.query
    assert result.rewrite is not None and result.rewrite.status == "fallback"
    assert result.hits == original.hits
    assert [stage.name for stage in result.stages] == ["bm25", "dense", "rrf"]


def test_valid_rewrite_retains_original_queries_and_numeric_strings(index: DenseIndex) -> None:
    assert validate_rewrite("NX-200 E-104 2.50 mm and -5%", "procedure E-104 NX-200 at -5% and 2.50 mm")
    for candidate in ("nx-200 E-104 2.50 mm", "NX-200 E-104 2.5 mm", "NX-200 E-104 2.50 mm 2.50"):
        with pytest.raises(RewriteError):
            validate_rewrite("NX-200 E-104 2.50 mm", candidate)
    retriever = StrategyRetriever(index, rewriter=FixtureRewriter("NX-200 E-104 maintenance"))
    result = retriever.search(SearchRequest(query="NX-200 E-104 service", access=ACCESS, strategy="rewrite"))
    assert result.original_query == "NX-200 E-104 service"
    assert result.rewrite is not None and result.rewrite.status == "applied"
    assert [stage.name for stage in result.stages] == ["bm25", "dense", "bm25_rewrite", "dense_rewrite", "rrf"]


def test_rewrite_protects_signed_values_and_falls_back_for_nonlocal_endpoint(index: DenseIndex) -> None:
    for changed in ("limit 5mm and 3%.", "limit -5mm and 3."):
        with pytest.raises(RewriteError):
            validate_rewrite("limit -5mm and 3%.", changed)
    result = StrategyRetriever(index, rewriter=OllamaRewriter("https://example.test")).search(
        SearchRequest(query="NX-200 E-104 service", access=ACCESS, strategy="rewrite")
    )
    assert result.hits and result.rewrite is not None and result.rewrite.status == "fallback"
