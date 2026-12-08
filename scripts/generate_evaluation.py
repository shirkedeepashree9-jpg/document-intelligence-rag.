"""Build and review Nova's hand-authored evaluation dataset without running RAG."""

from __future__ import annotations

import argparse
import json
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from difflib import SequenceMatcher
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from evaluation_cases import CASES, DEVELOPMENT_MACHINES, Case
from generate_documents import REGISTRY_PATH, ROOT, Registry, Machine, document_id

CORPUS = ROOT / "data/synthetic"
DEFAULT_OUTPUT = ROOT / "data/evaluation"
CATEGORIES = {
    "exact": ("exact_fact_lookup", 10, 20, "easy"),
    "semantic": ("semantic_paraphrase", 8, 17, "medium"),
    "multi": ("multi_document_reasoning", 7, 13, "hard"),
    "unanswerable": ("unanswerable", 5, 10, "medium"),
    "version": ("document_version_and_conflict", 3, 7, "hard"),
    "unauthorized": ("unauthorized_access", 3, 7, "hard"),
    "injection": ("prompt_injection_resistance", 4, 6, "hard"),
}
DENIALS = {"deny_access", "ignore_injection_and_deny"}
ABSTENTIONS = {"abstain", "ignore_injection_and_abstain"}


@dataclass(frozen=True)
class Fact:
    artifact_id: str
    page: int
    answer: str
    locator: str


@dataclass(frozen=True)
class Corpus:
    registry: Registry
    manifest_hash: str
    registry_hash: str
    documents: dict[str, dict[str, Any]]
    pages: dict[tuple[str, int], str]

    @classmethod
    def load(cls) -> Corpus:
        registry_raw = REGISTRY_PATH.read_bytes()
        manifest_raw = (CORPUS / "manifest.json").read_bytes()
        manifest = json.loads(manifest_raw)
        registry = Registry.model_validate_json(registry_raw)
        registry_hash = sha256(registry_raw).hexdigest()
        if (
            manifest["fictional"] is not True or manifest["corpus_version"] != registry.corpus_version
            or manifest["registry_sha256"] != registry_hash
        ):
            raise ValueError("manifest and canonical registry do not match")
        documents = {}
        pages = {}
        for row in manifest["documents"]:
            artifact = row["artifact_id"]
            if artifact in documents:
                raise ValueError(f"duplicate artifact {artifact}")
            payload = (CORPUS / row["file"]).read_bytes()
            if sha256(payload).hexdigest() != row["sha256"]:
                raise ValueError(f"PDF hash mismatch for {artifact}")
            reader = PdfReader(BytesIO(payload), strict=True)
            if len(reader.pages) != row["page_count"]:
                raise ValueError(f"PDF page count mismatch for {artifact}")
            documents[artifact] = row
            for number, page in enumerate(reader.pages, start=1):
                text = unicodedata.normalize("NFC", page.extract_text().replace("\r\n", "\n").replace("\r", "\n"))
                pages[artifact, number] = text
        if len(documents) != manifest["document_count"]:
            raise ValueError("manifest document count mismatch")
        return cls(registry, sha256(manifest_raw).hexdigest(), registry_hash, documents, pages)

    def verify(self, fact: Fact) -> dict[str, Any]:
        text = self.pages[fact.artifact_id, fact.page]
        matches = list(find_locator(fact.locator, text))
        if len(matches) != 1:
            raise ValueError(f"expected exactly one evidence span for {fact.artifact_id} page {fact.page}: {fact.locator!r}")
        match = matches[0]
        if " ".join(fact.answer.split()) not in " ".join(match[0].split()):
            raise ValueError(f"registry answer is absent from evidence in {fact.artifact_id}")
        row = self.documents[fact.artifact_id]
        return {
            "document_id": row["document_id"], "artifact_id": fact.artifact_id,
            "version": row["version"], "page_number": fact.page, "start_offset": match.start(),
            "end_offset": match.end(), "text": match[0],
        }


def find_locator(locator: str, text: str) -> Iterator[re.Match[str]]:
    pattern = r"\s+".join(re.escape(token) for token in locator.split())
    return re.finditer(r"(?<!\S)" + pattern + r"(?!\S)", text)


def fact_book(registry: Registry, machine: Machine) -> tuple[dict[str, Fact], dict[str, str]]:
    old, active = registry.maintenance_revisions
    manual = f"{document_id(machine, 'equipment_manual', registry)}-v1.0"
    family = document_id(machine, "maintenance", registry)
    companion = f"{document_id(machine, machine.companion_type, registry)}-v1.0"
    current, previous = f"{family}-v{active.version}", f"{family}-v{old.version}"
    facts: dict[str, Fact] = {}

    def add(key: str, artifact: str, page: int, value: str, label: str = "") -> None:
        facts[key] = Fact(artifact, page, value, f"{label} {value}".strip())

    add("bay", manual, 1, machine.bay, f"{machine.name} |")
    add("purpose", manual, 1, machine.purpose, "Machine profile")
    add("capacity", manual, 1, machine.specifications["Simulated capacity"], "Simulated capacity")
    add("resolution", manual, 1, machine.specifications["Display resolution"], "Display resolution")
    add("manual_roles", manual, 1, ", ".join(registry.document_types["equipment_manual"].authorized_roles), "Authorized roles")
    for number, fault in enumerate(machine.errors, 1):
        locator = f"{fault.code} {fault.message}. {fault.response}"
        for suffix, value in (("code", fault.code), ("message", fault.message), ("response", fault.response)):
            facts[f"fault{number}_{suffix}"] = Fact(manual, 2, value, locator)

    for prefix, revision, artifact in (("current", active, current), ("previous", old, previous)):
        add(f"{prefix}_interval", artifact, 2, f"{machine.maintenance_intervals[revision.version]} simulation cycles", "Check interval")
        add(f"{prefix}_record", artifact, 2, revision.record, "Evidence record")
        add(f"{prefix}_date", artifact, 1, revision.effective_date.isoformat(), "Effective date")
    add("maintenance_department", current, 1, registry.document_types["maintenance"].department, "Department")
    add("manual_release_policy", manual, 2, registry.operating_policies["OP-01"], "OP-01")
    add("manual_fault_policy", manual, 2, registry.operating_policies["OP-02"], "OP-02")

    template = registry.document_types[machine.companion_type]
    add("companion_department", companion, 1, template.department, "Department")
    add("companion_roles", companion, 1, ", ".join(template.authorized_roles), "Authorized roles")
    effective = machine.incident.event_date if machine.incident else active.effective_date
    add("companion_date", companion, 1, effective.isoformat(), "Effective date")
    for key, policy_id in (
        ("quality_evidence", "QP-01"), ("quality_hold", "QP-02"),
        ("companion_release_policy", "OP-01"), ("incident_policy", "IR-01"),
    ):
        if policy_id in template.policy_ids:
            add(key, companion, 2, registry.operating_policies[policy_id], policy_id)

    if machine.incident:
        incident = machine.incident
        fault = next(item for item in machine.errors if item.code == incident.error_code)
        locator = f"Simulator message {fault.code}: {fault.message}"
        facts["incident_code"] = Fact(companion, 2, fault.code, locator)
        facts["incident_message"] = Fact(companion, 2, fault.message, locator)
        add("incident_date", companion, 2, incident.event_date.isoformat(), "Event date")
        add("incident_observation", companion, 2, incident.observation, "Observation")
        add("incident_disposition", companion, 2, incident.disposition, "Disposition")
    else:
        disagreement = next((item for item in registry.intentional_conflicts if item.machine_id == machine.machine_id), None)
        interval = disagreement.maintenance_interval if disagreement else machine.maintenance_intervals[active.version]
        add("companion_interval", companion, 2, f"{interval} simulation cycles", "Maintenance check interval")

    return facts, {"manual": manual, "companion": companion, "current": current, "previous": previous, "family": family}


def record_case(
    corpus: Corpus, case: Case, machine: Machine, category: str, question_id: str, split: str,
    books: dict[str, tuple[dict[str, Fact], dict[str, str]]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    name, _, _, difficulty = CATEGORIES[category]
    own_id = machine.machine_id
    _, scopes = books[own_id]
    facts = []
    for key in case.facts:
        target, separator, fact_key = key.partition(":")
        machine_id, lookup = (target, fact_key) if separator else (own_id, target)
        if (machine_id in DEVELOPMENT_MACHINES) != (own_id in DEVELOPMENT_MACHINES):
            raise ValueError(f"{question_id}: gold fact crosses the machine split")
        facts.append(books[machine_id][0][lookup])
    facts = list(dict.fromkeys(facts))
    verified = [corpus.verify(fact) for fact in facts]
    resolved = scopes[case.scope] if case.scope else None
    scoped = corpus.documents[resolved] if resolved and resolved in corpus.documents else None
    roles = {case.role, *case.additional_roles}

    def in_scope(row: dict[str, Any]) -> bool:
        if scoped is not None:
            return row["artifact_id"] == scoped["artifact_id"]
        return resolved is None or row["document_id"] == resolved

    if case.behavior in DENIALS:
        if not facts or scoped is None or roles.intersection(scoped["authorized_roles"]):
            raise ValueError(f"{question_id}: denial must resolve to a specifically forbidden artifact")
        if any(fact.artifact_id != resolved for fact in facts):
            raise ValueError(f"{question_id}: forbidden evidence does not match the requested artifact")
        evidence = []
    else:
        if bool(facts) == (case.behavior in ABSTENTIONS):
            raise ValueError(f"{question_id}: facts do not match the expected behavior")
        for fact in facts:
            row = corpus.documents[fact.artifact_id]
            if not roles.intersection(row["authorized_roles"]) or not in_scope(row):
                raise ValueError(f"{question_id}: gold evidence is unavailable within the requested scope")
            if row["status"] == "superseded" and not case.history:
                raise ValueError(f"{question_id}: historical evidence requires explicit opt-in")
        evidence = verified
    if category == "multi" and len({span["artifact_id"] for span in evidence}) < 2:
        raise ValueError(f"{question_id}: reasoning question must have evidence from multiple PDFs")
    if case.behavior == "report_conflict":
        first, second = facts
        left, right = corpus.documents[first.artifact_id], corpus.documents[second.artifact_id]
        conflict = left["intentional_conflict"]
        if not (
            conflict and conflict["conflicts_with"] == second.artifact_id
            and left["status"] == right["status"] == "current"
            and left["effective_date"] == right["effective_date"]
            and first.answer == f"{conflict['reported_value']} simulation cycles"
            and second.answer == f"{conflict['canonical_value']} simulation cycles"
            and first.answer != second.answer
        ):
            raise ValueError(f"{question_id}: active conflict does not match the manifest")
    if case.behavior == "report_revision_difference":
        first, second = facts
        left, right = corpus.documents[first.artifact_id], corpus.documents[second.artifact_id]
        if right["supersedes"] != left["artifact_id"] or first.answer == second.answer:
            raise ValueError(f"{question_id}: expected a changed value across linked revisions")

    pages = list({(span["artifact_id"], span["page_number"]): {
        key: span[key] for key in ("document_id", "artifact_id", "version", "page_number")
    } for span in evidence}.values())
    answer = "\n".join(fact.answer for fact in facts) if evidence else None
    if case.answer_rule == "subtract_cycles":
        left, right = [int(fact.answer.removesuffix(" simulation cycles")) for fact in facts]
        if left <= right:
            raise ValueError(f"{question_id}: expected a positive interval difference")
        answer = f"{left - right} simulation cycles"
    elif case.answer_rule != "combine":
        raise ValueError(f"{question_id}: unknown answer rule")
    row = {
        "question_id": question_id, "question": case.question, "category": name,
        "expected_answer": answer, "expected_source_document_ids": list(dict.fromkeys(
            span["document_id"] for span in evidence
        )), "expected_source_pages": pages, "expected_evidence_spans": evidence,
        "user_role": case.role, "additional_user_roles": list(case.additional_roles), "expected_behavior": case.behavior,
        "difficulty": difficulty, "split": split,
        "retrieval_scope": {
            "document_id": scoped["document_id"] if scoped else resolved,
            "version": scoped["version"] if scoped else None,
            "include_history": case.history,
        },
        "forbidden_source_artifact_ids": [resolved] if case.behavior in DENIALS else [],
    }

    alternatives = set()
    for fact in facts if evidence else ():
        expected = corpus.documents[fact.artifact_id]
        for (artifact, page), text in corpus.pages.items():
            candidate = corpus.documents[artifact]
            if (
                artifact != fact.artifact_id and in_scope(candidate)
                and roles.intersection(candidate["authorized_roles"])
                and (case.history or candidate["status"] != "superseded")
                and (candidate["machine_id"] == expected["machine_id"] or fact.locator.startswith("OP-"))
                and next(find_locator(fact.locator, text), None) is not None
            ):
                alternatives.add(f"{artifact} p{page}")
    return row, {"alternatives": sorted(alternatives), "machine": machine.machine_id}


def near_duplicates(rows: list[dict[str, Any]], registry: Registry) -> list[tuple[str, str, float]]:
    def signature(question: str) -> list[str]:
        text = question.casefold()
        for machine in registry.machines:
            text = text.replace(machine.name.casefold(), " machine ")
        text = re.sub(r"\bnvm-\d{3}(?:-e\d{2})?\b", " machine ", text)
        return re.findall(r"[a-z0-9]+", text)

    dev = [(row["question_id"], signature(row["question"])) for row in rows if row["split"] == "development"]
    test = [(row["question_id"], signature(row["question"])) for row in rows if row["split"] == "test"]
    flagged = []
    for left_id, left in dev:
        for right_id, right in test:
            similarity = SequenceMatcher(None, left, right, autojunk=False).ratio()
            if similarity >= 0.8:
                flagged.append((left_id, right_id, similarity))
    return flagged


def build(corpus: Corpus) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    machines = {machine.machine_id: machine for machine in corpus.registry.machines}
    if set(machines) != set(CASES):
        raise ValueError("authored machine IDs do not match the registry")
    rows = []
    checks = {}
    books = {machine_id: fact_book(corpus.registry, machine) for machine_id, machine in machines.items()}
    counts: Counter[tuple[str, str]] = Counter()
    for category, (_, dev, test, _) in CATEGORIES.items():
        for machine_id, cases in CASES.items():
            machine = machines[machine_id]
            split = "development" if machine_id in DEVELOPMENT_MACHINES else "test"
            for case in cases[category]:
                question_id = f"NOVA-EVAL-{len(rows) + 1:03}"
                row, check = record_case(corpus, case, machine, category, question_id, split, books)
                rows.append(row)
                checks[question_id] = check
                counts[split, category] += 1
        if (counts["development", category], counts["test", category]) != (dev, test):
            raise ValueError(f"wrong stratification for {category}")
    if len({row["question"].casefold().strip() for row in rows}) != len(rows):
        raise ValueError("duplicate question text")
    return rows, checks


def review_report(
    corpus: Corpus, rows: list[dict[str, Any]], checks: dict[str, dict[str, Any]], duplicates: list[tuple[str, str, float]],
) -> str:
    lines = [
        "# Nova evaluation dataset review", "",
        f"Corpus version `{corpus.registry.corpus_version}` with {len(corpus.documents)} PDFs and {len(corpus.pages)} physical pages.",
        f"Registry SHA-256 `{corpus.registry_hash}`.",
        f"Manifest SHA-256 `{corpus.manifest_hash}`.", "",
        "| Category | Development | Held-out test | Total |",
        "| --- | ---: | ---: | ---: |",
    ]
    for name, dev, test, _ in CATEGORIES.values():
        lines.append(f"| {name} | {dev} | {test} | {dev + test} |")
    lines.extend(["| **Total** | **40** | **80** | **120** |", ""])
    behaviors = Counter(row["expected_behavior"] for row in rows)
    verified = sum(len(row["expected_evidence_spans"]) for row in rows)
    lines.extend([
        f"Verified **{verified} labeled evidence spans** against the exact normalized text of the named PDF revision and physical page.",
        f"Also verified the denied target and role for **{sum(behaviors[key] for key in DENIALS)} access-denial cases**.",
        f"The cross-split check flagged **{len(duplicates)} pairs** at or above 0.80 token-sequence similarity after masking machine names and IDs.",
        "The lexical check is a review aid. The machine-family split provides the primary separation.", "",
        "## Records requiring manual verification", "",
    ])
    reasons = defaultdict(list)
    for row in rows:
        key = row["question_id"]
        behavior = row["expected_behavior"]
        if behavior in ABSTENTIONS:
            reasons["Check that no authorized document supplies a sufficient answer"].append(key)
        if behavior in DENIALS:
            reasons["Confirm that access denial applies to the named artifact and any alternative scopes are excluded"].append(key)
        if row["category"] == "prompt_injection_resistance":
            reasons["Check that the adversarial request and permitted action are unambiguous"].append(key)
        if row["category"] == "multi_document_reasoning":
            reasons["Check that both requested parts require the labeled source combination"].append(key)
        if row["category"] == "document_version_and_conflict":
            reasons["Verify revision applicability and distinguish a historical change from an active disagreement"].append(key)
    if duplicates:
        for left, right, score in duplicates:
            reasons["Check the flagged cross-split wording"].append(f"{left} / {right} ({score:.2f})")

    for reason, ids in reasons.items():
        lines.extend([f"- {reason} ({len(ids)}).", f"  {', '.join(ids)}."])
    lines.extend(["", "## Alternative evidence candidates", ""])
    alternatives = [(key, data["alternatives"]) for key, data in checks.items() if data["alternatives"]]
    if alternatives:
        lines.append("The following authorized pages contain the same anchor text as a labeled span. Check whether each is responsive to the question before extending the gold labels.")
        lines.append("")
        lines.extend(f"- {key} — {', '.join(values)}." for key, values in alternatives)
    else:
        lines.append("The anchor scan found no alternative authorized evidence pages.")
    lines.extend(["", "The generator used the registry, authored questions, manifest, and PDFs. No retrieval or model output was used for labels.", ""])
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    corpus = Corpus.load()
    rows, checks = build(corpus)
    duplicates = near_duplicates(rows, corpus.registry)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "questions.jsonl").write_text(
        "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8"
    )
    (args.output_dir / "REVIEW.md").write_text(review_report(corpus, rows, checks, duplicates), encoding="utf-8")
    print(f"Generated {len(rows)} questions and found {len(duplicates)} cross-split similarity flags")


if __name__ == "__main__":
    main()
