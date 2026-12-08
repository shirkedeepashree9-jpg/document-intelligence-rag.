import math
from collections.abc import Sequence
from time import perf_counter

from .contracts import (
    CandidateScore, ChunkSource, RetrievalStage, RewriteTrace, SearchHit, SearchRequest, SearchResult,
)
from .dense import DenseIndex
from .fusion import reciprocal_rank_fusion
from .lexical import bm25
from .reranker import Reranker
from .rewrite import Rewriter, RewriteError, validate_rewrite

Ranked = list[tuple[ChunkSource, float]]


def _elapsed(start: float) -> float:
    return round((perf_counter() - start) * 1000, 3)


def _stage(name: str, started: float, results: Ranked) -> RetrievalStage:
    return RetrievalStage(
        name=name,
        latency_ms=_elapsed(started),
        candidates=[
            CandidateScore(
                chunk_id=source.chunk_id, document_id=source.document_id, version=source.version,
                page_number=source.page_number, rank=rank, score=score,
            )
            for rank, (source, score) in enumerate(results, start=1)
        ],
    )


def _fused(rankings: Sequence[Ranked], constant: float) -> Ranked:
    sources = {source.chunk_id: source for ranking in rankings for source, _ in ranking}
    ids = [[source.chunk_id for source, _ in ranking] for ranking in rankings]
    return [(sources[chunk_id], score) for chunk_id, score in reciprocal_rank_fusion(ids, constant)]


class StrategyRetriever:
    def __init__(
        self, index: DenseIndex, *, reranker: Reranker | None = None, rewriter: Rewriter | None = None,
    ) -> None:
        self.index = index
        self.reranker = reranker
        self.rewriter = rewriter

    def search(self, request: SearchRequest) -> SearchResult:
        started = perf_counter()
        stages: list[RetrievalStage] = []
        revisions: dict[str, str] = {}
        rewrite = None
        ranks: list[Ranked] = []
        eligible: list[ChunkSource] = []

        def dense(query: str) -> Ranked:
            hits = self.index.search(
                query, request.access, top_k=request.candidate_k,
                document_id=request.document_id, version=request.version, include_history=request.include_history,
                allowed_artifact_ids=request.allowed_artifact_ids,
            )
            return [(hit.source, hit.score) for hit in hits]

        if request.strategy != "dense":
            start = perf_counter()
            eligible = self.index.eligible_sources(
                request.access, document_id=request.document_id, version=request.version,
                include_history=request.include_history,
                allowed_artifact_ids=request.allowed_artifact_ids,
            )
            lexical = bm25(request.query, eligible, request.candidate_k)
            ranks.append(lexical)
            stages.append(_stage("bm25", start, lexical))

        if request.strategy != "bm25":
            start = perf_counter()
            provider = self.index.embeddings.provider
            revisions["embedding"] = f"{provider.model_id}@{provider.revision}"
            vector = dense(request.query)
            ranks.append(vector)
            stages.append(_stage("dense", start, vector))

        if request.strategy == "rewrite":
            start = perf_counter()
            try:
                if self.rewriter is None:
                    raise RewriteError("rewriter is not configured")
                revisions["rewriter"] = self.rewriter.model_revision
                if not eligible:
                    raise RewriteError("no eligible passages")
                rewritten = validate_rewrite(request.query, self.rewriter.rewrite(request.query))
                status = "applied" if rewritten != request.query.strip() else "unchanged"
                rewrite = RewriteTrace(status=status, query=rewritten, latency_ms=_elapsed(start))
                if status == "applied":
                    bm_start = perf_counter()
                    lexical_rewrite = bm25(rewritten, eligible, request.candidate_k)
                    bm_stage = _stage("bm25_rewrite", bm_start, lexical_rewrite)
                    dense_start = perf_counter()
                    vector_rewrite = dense(rewritten)
                    ranks.extend((lexical_rewrite, vector_rewrite))
                    stages.extend((bm_stage, _stage("dense_rewrite", dense_start, vector_rewrite)))
            except ValueError as exc:
                rewrite = RewriteTrace(status="fallback", reason=str(exc), latency_ms=_elapsed(start))

        ranked = ranks[0]
        if len(ranks) > 1:
            start = perf_counter()
            ranked = _fused(ranks, request.fusion_constant)
            stages.append(_stage("rrf", start, ranked))
        if request.strategy == "rerank":
            start = perf_counter()
            if self.reranker is None:
                raise ValueError("rerank strategy requires a configured cross-encoder")
            revisions["reranker"] = self.reranker.model_revision
            if ranked:
                scores = self.reranker.score(request.query, [source.text for source, _ in ranked])
                if len(scores) != len(ranked) or not all(math.isfinite(score) for score in scores):
                    raise ValueError("cross-encoder scores do not match the candidate list")
                ranked = sorted(
                    [(source, score) for (source, _), score in zip(ranked, scores, strict=True)],
                    key=lambda result: -result[1],
                )
            stages.append(_stage("cross_encoder", start, ranked))

        return SearchResult(
            original_query=request.query, strategy=request.strategy, top_k=request.top_k,
            candidate_k=request.candidate_k, fusion_constant=request.fusion_constant,
            document_id=request.document_id, version=request.version,
            include_history=request.include_history,
            roles=sorted(request.access.roles), classifications=sorted(request.access.classifications),
            hits=[
                SearchHit(source=source, rank=rank, score=score)
                for rank, (source, score) in enumerate(ranked[:request.top_k], start=1)
            ],
            stages=stages, model_revisions=revisions, rewrite=rewrite, latency_ms=_elapsed(started),
        )
