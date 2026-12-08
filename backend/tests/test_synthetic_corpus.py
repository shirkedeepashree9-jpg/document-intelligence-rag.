import hashlib
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from pypdf import PdfReader

ROOT = Path(__file__).resolve().parents[2]
REGISTRY = ROOT / "data" / "fact_registry.json"
OUTPUT_DIR = ROOT / "data" / "synthetic"
GENERATOR = ROOT / "scripts" / "generate_documents.py"


def run_generator(output_dir: Path) -> None:
    subprocess.run(
        [sys.executable, str(GENERATOR), "--output-dir", str(output_dir)],
        check=True,
        capture_output=True,
        text=True,
    )


@pytest.fixture(scope="module")
def generated(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output_dir = tmp_path_factory.mktemp("synthetic")
    run_generator(output_dir)
    return output_dir


def read_manifest(output_dir: Path) -> dict[str, Any]:
    return json.loads((output_dir / "manifest.json").read_text(encoding="utf-8"))


def test_corpus_inventory_and_pdf_metadata(generated: Path) -> None:
    manifest = read_manifest(generated)
    docs = manifest["documents"]

    assert manifest["fictional"] is True
    assert manifest["registry_sha256"] == hashlib.sha256(REGISTRY.read_bytes()).hexdigest()
    assert manifest["document_count"] == len(docs) == 24
    assert Counter(row["document_type"] for row in docs) == {
        "equipment_manual": 6,
        "maintenance": 12,
        "quality_policy": 2,
        "incident_report": 2,
        "operating_procedure": 2,
    }
    per_machine = Counter(row["machine_id"] for row in docs)
    assert len(per_machine) == 6 and set(per_machine.values()) == {4}
    assert len({row["artifact_id"] for row in docs}) == 24
    assert {file.name for file in generated.glob("*.pdf")} == {row["file"] for row in docs}

    for row in docs:
        path = generated / row["file"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == row["sha256"]
        reader = PdfReader(path, strict=True)
        assert len(reader.pages) == row["page_count"] == 2
        assert reader.metadata is not None
        assert reader.metadata.author == manifest["company"]
        assert reader.metadata.title == row["title"]
        assert reader.metadata.subject == f"{row['document_id']} v{row['version']}"

        for number, page in enumerate(reader.pages, start=1):
            text = page.extract_text()
            assert manifest["disclaimer"] in text
            assert row["document_id"] in text
            assert f"Page {number}" in text.splitlines()
        first_page = reader.pages[0].extract_text()
        assert row["machine_id"] in first_page
        assert row["department"] in first_page
        assert row["classification"] in first_page
        assert row["effective_date"] in first_page
        assert f"v{row['version']}" in first_page
        assert ", ".join(row["authorized_roles"]) in first_page


def test_revision_changes_and_intentional_conflicts(generated: Path) -> None:
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    docs = {row["artifact_id"]: row for row in read_manifest(generated)["documents"]}
    machines = {machine["machine_id"]: machine for machine in registry["machines"]}
    successors = [row for row in docs.values() if row["supersedes"]]
    conflicts = [row for row in docs.values() if row["intentional_conflict"]]
    assert len(successors) == 6
    assert len(conflicts) == len(registry["intentional_conflicts"]) == 3

    def revision_text(row: dict[str, Any]) -> str:
        return PdfReader(generated / row["file"]).pages[1].extract_text()

    for current in successors:
        previous = docs[current["supersedes"]]
        intervals = machines[current["machine_id"]]["maintenance_intervals"]
        assert previous["status"] == "superseded"
        assert current["status"] == "current"
        assert previous["document_id"] == current["document_id"]
        assert previous["effective_date"] < current["effective_date"]
        assert intervals[previous["version"]] != intervals[current["version"]]
        for row in (previous, current):
            expected = intervals[row["version"]]
            assert f"Check interval\n{expected} simulation cycles" in revision_text(row)

    for row in conflicts:
        conflict = row["intentional_conflict"]
        target = docs[conflict["conflicts_with"]]
        assert row["machine_id"] == target["machine_id"]
        assert row["effective_date"] == target["effective_date"]
        assert conflict["reported_value"] != conflict["canonical_value"]
        assert f"Maintenance check interval\n{conflict['reported_value']} simulation cycles" in revision_text(row)
        assert f"Check interval\n{conflict['canonical_value']} simulation cycles" in revision_text(target)


def test_corpus_rebuild_matches_fixtures_byte_for_byte(generated: Path, tmp_path: Path) -> None:
    run_generator(tmp_path)
    expected_names = {file.name for file in generated.iterdir()}
    assert {file.name for file in tmp_path.iterdir()} == expected_names
    assert {file.name for file in OUTPUT_DIR.iterdir()} == expected_names
    for name in sorted(expected_names):
        assert (generated / name).read_bytes() == (tmp_path / name).read_bytes() == (OUTPUT_DIR / name).read_bytes()
