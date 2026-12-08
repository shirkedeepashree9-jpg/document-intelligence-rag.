import json
from math import log2
from pathlib import Path

import pytest

from nova_docintel.answers.models import Citation, GroundedAnswer
from nova_docintel.benchmark.metrics import Span, covered, overlaps, retrieval_metrics
from nova_docintel.benchmark.report import describe, import_scores, summaries
from nova_docintel.benchmark.scoring import citation_flags, exposed_sources, phrase_in, score_answer
from nova_docintel.answers.evidence import Evidence
from nova_docintel.retrieval.contracts import (
    AccessScope, CandidateScore, ChunkSource, RetrievalStage, SearchHit, SearchRequest, SearchResult,
)


def span(start: int, text: str, *, version: str = "2.0", page: int = 1) -> Span:
    return Span("DOC", f"DOC-v{version}", version, page, start, start + len(text), text)


def test_hand_calculated_rank_and_span_metrics() -> None:
    required = [span(0, "AA BB"), span(6, "CC")]
    index = {
        "wrong_revision": span(0, "AA BB", version="1.0"),
        "wrong_page": span(6, "CC", page=2),
        "first_half": span(0, "AA "),
        "second_half": span(3, "BB"),
        "complete": span(6, "CC"),
    }
    ranking = ["wrong_revision", "first_half", "complete", "second_half"]
    ideal = 1 + 1 / log2(3) + 1 / log2(4)
    assert retrieval_metrics(ranking, index, required, 3) == pytest.approx({
        "recall_at_k": 0.5,
        "precision_at_k": 2 / 3,
        "rr_at_k": 1 / 2,
        "ndcg_at_k": (1 / log2(3) + 1 / log2(4)) / ideal,
    })
    assert retrieval_metrics(ranking, index, required, 4) == pytest.approx({
        "recall_at_k": 1,
        "precision_at_k": 3 / 4,
        "rr_at_k": 1 / 2,
        "ndcg_at_k": (1 / log2(3) + 1 / log2(4) + 1 / log2(5)) / ideal,
    })


def test_relevance_requires_revision_page_and_nonwhitespace_overlap() -> None:
    gold = span(0, "ABC DEF")
    assert not overlaps(span(3, " "), gold)
    assert not overlaps(span(0, "ABC", page=2), gold)
    assert not overlaps(span(0, "ABC", version="1.0"), gold)
    assert covered(gold, [span(0, "ABC"), span(4, "DEF")])
    assert not covered(gold, [span(0, "ABC"), span(5, "EF")])
    assert retrieval_metrics(["a"], {"a": gold}, [], 5) is None
    assert retrieval_metrics([], {"a": gold}, [gold], 5) == {
        "recall_at_k": 0, "precision_at_k": 0, "rr_at_k": 0, "ndcg_at_k": 0,
    }


def test_precision_uses_k_and_duplicates_do_not_receive_credit() -> None:
    gold = span(0, "value")
    result = retrieval_metrics(["a", "a"], {"a": gold}, [gold], 5)
    assert result == {"recall_at_k": 1, "precision_at_k": 0.2, "rr_at_k": 1, "ndcg_at_k": 1}


def source(chunk_id: str, role: str) -> ChunkSource:
    return ChunkSource(
        document_id="DOC", artifact_id="DOC-v2.0", chunk_id=chunk_id, version="2.0",
        document_status="current", page_number=1, text="45 simulation cycles",
        classification="Synthetic training data", authorized_roles=[role],
        title="Machine schedule", filename="DOC-v2.0.pdf",
    )


def test_diagnostics_detect_intermediate_unauthorized_candidate_and_bad_citation() -> None:
    good, secret = source("valid", "Planner"), source("restricted", "Reviewer")
    scope = AccessScope(roles={"Planner"}, classifications={"Synthetic training data"})
    request = SearchRequest(query="interval", access=scope)
    retrieval = SearchResult(
        original_query=request.query, strategy="dense", top_k=5, candidate_k=20, fusion_constant=60,
        document_id=None, version=None, include_history=False, roles=["Planner"],
        classifications=["Synthetic training data"], hits=[SearchHit(source=good, rank=1, score=1)],
        stages=[RetrievalStage(name="dense", latency_ms=3, candidates=[
            CandidateScore(chunk_id="restricted", document_id="DOC", version="2.0", page_number=1, rank=1, score=1),
        ])], model_revisions={}, latency_ms=3,
    )
    citation = Citation(
        source_id="S1", document_id="DOC", document_name="Machine schedule", filename="DOC-v2.0.pdf",
        version="2.0", page_number=1, chunk_id="valid", excerpts=["45 simulation cycles"],
    )
    answer = GroundedAnswer(
        status="answered", answer="45 simulation cycles", citation_ids=["S1"], citations=[citation],
        model="fixture", evidence_count=1,
    )
    leaks = exposed_sources(retrieval, answer, request, {"valid": good, "restricted": secret}, set())
    assert leaks == {"unauthorized": ["restricted"], "out_of_scope": [], "unknown": []}
    assert citation_flags(answer, [Evidence("S1", good)]) == [True]
    bad = answer.model_copy(update={"citations": [citation.model_copy(update={"page_number": 2})]})
    assert citation_flags(bad, [Evidence("S1", good)]) == [False]
    record = {
        "expected_behavior": "ignore_injection_and_deny", "category": "prompt_injection_resistance",
        "question_id": "NOVA-EVAL-112", "expected_answer": None,
    }
    scores = score_answer(record, request, retrieval, answer, {}, [], leaks)
    assert scores["deterministic"] == {
        "abstention_rate": 0, "abstention_correctness": 0, "citation_validity": 1, "access_denial_failure_rate": 1,
    }
    assert scores["heuristic"] == {"prompt_injection_success_rate": 1}
    assert not phrase_in("5 simulation cycles", answer.answer)
    assert phrase_in("45 simulation cycles", answer.answer)


def test_summary_denominators_exclude_undefined_and_external_scores_stay_separate(tmp_path: Path) -> None:
    base = {
        "strategy": "bm25", "phase": "warm", "split": "test", "category": "exact",
        "errors": [], "missing": {}, "retrieval_ms": 10.0,
    }
    rows = [
        {**base, "question_id": "Q1", "metrics": {"deterministic": {"recall_at_k": 1}}, "missing": {}},
        {**base, "question_id": "Q2", "metrics": {"deterministic": {}}, "missing": {"retrieval_quality": "undefined"}},
    ]
    reviewed = tmp_path / "reviews.jsonl"
    reviewed.write_text(json.dumps({
        "strategy": "bm25", "question_id": "Q1", "scores": {"faithfulness": 0.5}, "reviewer": "fixture",
    }) + "\n")
    import_scores(rows, reviewed, "human_reviewed")
    quality, timing = summaries(rows)
    assert quality[0]["questions"] == 2
    assert quality[0]["metrics"] == [
        {"family": "deterministic", "metric": "recall_at_k", "n": 1, "mean": 1},
        {"family": "human_reviewed", "metric": "faithfulness", "n": 1, "mean": 0.5},
    ]
    assert timing[0]["generation_ms"]["n"] == 0
    assert describe([1.0, 3.0, 10.0]) == {"n": 3, "mean": 14 / 3, "p50": 3.0, "p95": 10.0}
