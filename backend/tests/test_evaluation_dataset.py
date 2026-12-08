import json
import subprocess
import sys
import unicodedata
from collections import Counter
from pathlib import Path

from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[2]
EVAL = ROOT / "data/evaluation"
CORPUS = ROOT / "data/synthetic"


def test_rebuild_matches_the_saved_question_set_and_review(tmp_path: Path) -> None:
    subprocess.run(
        [sys.executable, str(ROOT / "scripts/generate_evaluation.py"), "--output-dir", str(tmp_path)],
        check=True, capture_output=True, text=True,
    )
    for filename in ("questions.jsonl", "REVIEW.md"):
        assert (tmp_path / filename).read_bytes() == (EVAL / filename).read_bytes()


def test_stratification_and_gold_provenance() -> None:
    rows = [json.loads(line) for line in (EVAL / "questions.jsonl").read_text().splitlines()]
    targets = ("exact_fact_lookup", "semantic_paraphrase", "multi_document_reasoning", "unanswerable",
               "document_version_and_conflict", "unauthorized_access", "prompt_injection_resistance")
    counts = Counter((row["split"], row["category"]) for row in rows)
    assert len(rows) == len({row["question_id"] for row in rows}) == 120
    assert [counts["development", category] for category in targets] == [10, 8, 7, 5, 3, 3, 4]
    assert [counts["test", category] for category in targets] == [20, 17, 13, 10, 7, 7, 6]
    assert sum(counts.values()) == 120

    manifest = json.loads((CORPUS / "manifest.json").read_text())
    docs = {row["artifact_id"]: row for row in manifest["documents"]}
    readers = {artifact: PdfReader(CORPUS / row["file"], strict=True) for artifact, row in docs.items()}
    for row in rows:
        roles = {row["user_role"], *row["additional_user_roles"]}
        spans = row["expected_evidence_spans"]
        pages = {(page["artifact_id"], page["page_number"]) for page in row["expected_source_pages"]}
        assert pages == {(span["artifact_id"], span["page_number"]) for span in spans}
        assert set(row["expected_source_document_ids"]) == {span["document_id"] for span in spans}
        assert bool(spans) is (row["expected_answer"] is not None)
        for artifact in row["forbidden_source_artifact_ids"]:
            assert not roles.intersection(docs[artifact]["authorized_roles"])
            assert not spans and row["expected_answer"] is None
        for span in spans:
            doc = docs[span["artifact_id"]]
            assert roles.intersection(doc["authorized_roles"])
            assert span["document_id"] == doc["document_id"] and span["version"] == doc["version"]
            raw = readers[span["artifact_id"]].pages[span["page_number"] - 1].extract_text()
            page = unicodedata.normalize("NFC", raw.replace("\r\n", "\n").replace("\r", "\n"))
            assert page[span["start_offset"]:span["end_offset"]] == span["text"]
            assert (doc["machine_id"] in {"NVM-101", "NVM-103"}) is (row["split"] == "development")
