import re
from collections import defaultdict
from dataclasses import dataclass

from nova_docintel.retrieval.contracts import ChunkSource, SearchRequest, SearchResult

from .models import Citation, EvidenceConflict, ModelAnswer

INTERVAL = re.compile(r"(?m)^[ \t]*(?:Maintenance check interval|Check interval)[ \t]*\n[ \t]*(\d+ simulation cycles)\b")
INTERVAL_QUESTION = re.compile(r"\b(intervals?|cycles?|how often|frequency|frequently|cadence)\b", re.I)
MACHINE_ID = re.compile(r"\bNVM-[0-9]{3}\b", re.I)


@dataclass(frozen=True)
class Evidence:
    source_id: str
    chunk: ChunkSource

    def citation(self, excerpts: list[str]) -> Citation:
        chunk = self.chunk
        assert chunk.filename and chunk.title
        return Citation(
            source_id=self.source_id, document_id=chunk.document_id, document_name=chunk.title,
            filename=chunk.filename, version=chunk.version, page_number=chunk.page_number,
            chunk_id=chunk.chunk_id, excerpts=excerpts,
        )


def select_evidence(request: SearchRequest, result: SearchResult) -> list[Evidence]:
    sources = {}
    requested_machines = {value.upper() for value in MACHINE_ID.findall(request.query)}
    for hit in result.hits:
        chunk = hit.source
        if (
            chunk.title and chunk.filename
            and chunk.classification in request.access.classifications
            and request.access.roles.intersection(chunk.authorized_roles)
            and (request.allowed_artifact_ids is None or chunk.artifact_id in request.allowed_artifact_ids)
            and (not requested_machines or chunk.machine_id in requested_machines)
            and (request.document_id is None or request.document_id == chunk.document_id)
            and (request.version is None or request.version == chunk.version)
            and (request.version is not None or request.include_history or chunk.document_status != "superseded")
        ):
            sources.setdefault(chunk.chunk_id, chunk)
    return [Evidence(f"S{number}", chunk) for number, chunk in enumerate(sources.values(), start=1)]


def _find_excerpt(text: str, quote: str) -> str | None:
    phrase = r"\s+".join(re.escape(part) for part in quote.split())
    match = re.search(r"(?<![\w+±−-])" + phrase + r"(?!\w|[.,]\d)", text)
    return match.group() if match else None


def validate_answer(output: ModelAnswer, evidence: list[Evidence]) -> list[Citation]:
    if output.status == "abstained":
        if output.answer.strip() or output.citation_ids:
            raise ValueError("abstention must have an empty answer and no citations")
        return []

    available = {item.source_id: item for item in evidence}
    ids = output.citation_ids
    if not ids or len(ids) != len(set(ids)) or any(source_id not in available for source_id in ids):
        raise ValueError("citation IDs must uniquely identify supplied sources")

    quotes = [line.strip() for line in output.answer.splitlines() if line.strip()]
    if not 1 <= len(quotes) <= 3 or any(not any(char.isalnum() for char in quote) for quote in quotes):
        raise ValueError("an answer must contain one to three exact excerpts")

    matches: dict[str, list[str]] = defaultdict(list)
    for quote in quotes:
        supported = False
        for source_id in ids:
            excerpt = _find_excerpt(available[source_id].chunk.text, quote)
            if excerpt is not None:
                matches[source_id].append(excerpt)
                supported = True
        if not supported:
            raise ValueError("every answer excerpt must occur in a cited source")
    if set(matches) != set(ids):
        raise ValueError("every cited source must support at least one answer excerpt")
    return [available[source_id].citation(list(dict.fromkeys(matches[source_id]))) for source_id in ids]


def find_conflicts(
    request: SearchRequest, evidence: list[Evidence],
) -> tuple[list[EvidenceConflict], list[Citation]]:
    if INTERVAL_QUESTION.search(request.query) is None:
        return [], []
    question = request.query.casefold()
    named = {
        chunk.machine_id for item in evidence if (chunk := item.chunk).machine_id
        and (chunk.machine_id.casefold() in question or (chunk.title or "").partition(" | ")[0].casefold() in question)
    }
    active: dict[tuple[str, str], list[tuple[Evidence, re.Match[str]]]] = defaultdict(list)
    historical: dict[str, list[tuple[Evidence, re.Match[str]]]] = defaultdict(list)
    for item in evidence:
        chunk = item.chunk
        if not chunk.machine_id or (named and chunk.machine_id not in named):
            continue
        match = INTERVAL.search(chunk.text)
        if match is None:
            continue
        if chunk.document_status == "current" and chunk.effective_date:
            active[chunk.machine_id, chunk.effective_date].append((item, match))
        if request.include_history and request.version is None:
            historical[chunk.document_id].append((item, match))

    conflicts = []
    citations = {}
    for kind, groups in (("active_conflict", active.values()), ("historical_difference", historical.values())):
        for group in groups:
            values = list(dict.fromkeys(match[1] for _, match in group))
            distinct_documents = {item.chunk.artifact_id for item, _ in group}
            if len(values) < 2 or len(distinct_documents) < 2:
                continue
            conflicts.append(EvidenceConflict(
                kind=kind, machine_id=group[0][0].chunk.machine_id or "",
                values=values, citation_ids=[item.source_id for item, _ in group],
            ))
            for item, match in group:
                citations[item.source_id] = item.citation([match[0].strip()])
    return conflicts, list(citations.values())
