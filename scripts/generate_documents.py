"""Generate Nova Manufacturing's synthetic PDF fixtures and inventory."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date
from io import BytesIO
from pathlib import Path
from typing import Annotated, Literal
from xml.sax.saxutils import escape

from pydantic import BaseModel, Field
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Flowable, PageBreak, Paragraph, SimpleDocTemplate, Table, TableStyle

ROOT = Path(__file__).resolve().parents[1]
REGISTRY_PATH = ROOT / "data" / "fact_registry.json"
OUTPUT_DIR = ROOT / "data" / "synthetic"
Kind = Literal["equipment_manual", "maintenance", "quality_policy", "operating_procedure", "incident_report"]
Interval = Annotated[int, Field(gt=0)]
NAVY = colors.HexColor("#122637")
TEAL = colors.HexColor("#126B66")
MUTED = colors.HexColor("#425768")
PALE = colors.HexColor("#EDF4F5")
BORDER = colors.HexColor("#CCDADD")

TITLE = ParagraphStyle("title", fontName="Helvetica-Bold", fontSize=28, leading=33, textColor=NAVY, spaceAfter=8)
SUBTITLE = ParagraphStyle("subtitle", fontSize=12, leading=17, textColor=MUTED, spaceAfter=18)
HEADING = ParagraphStyle("heading", fontName="Helvetica-Bold", fontSize=13, leading=17, textColor=TEAL, spaceBefore=19, spaceAfter=7)
BODY = ParagraphStyle("body", fontSize=10.5, leading=16, textColor=NAVY, spaceAfter=8)
CELL = ParagraphStyle("cell", fontSize=9.5, leading=13, textColor=NAVY)
COLUMN = ParagraphStyle("column", parent=CELL, fontName="Helvetica-Bold", textColor=colors.white)


class Fault(BaseModel):
    code: str
    message: str
    response: str


class Incident(BaseModel):
    event_date: date
    error_code: str
    observation: str
    disposition: str


class Machine(BaseModel):
    machine_id: str = Field(pattern=r"^NVM-[0-9]{3}$")
    name: str
    bay: str
    purpose: str
    specifications: dict[str, str]
    errors: list[Fault]
    maintenance_intervals: dict[str, Interval]
    companion_type: Literal["quality_policy", "operating_procedure", "incident_report"]
    incident: Incident | None = None


class Revision(BaseModel):
    version: str = Field(pattern=r"^[0-9]+\.[0-9]+$")
    effective_date: date
    status: Literal["superseded", "current"]
    record: str


class DocumentType(BaseModel):
    code: str = Field(pattern=r"^[A-Z]{3}$")
    title: str
    department: str
    authorized_roles: list[str]
    policy_ids: list[str]


class Conflict(BaseModel):
    machine_id: str
    document_type: Literal["quality_policy", "operating_procedure"]
    maintenance_interval: Interval


class Registry(BaseModel):
    schema_version: Literal[1]
    corpus_version: str
    company: str
    seed: int
    classification: str
    disclaimer: str
    maintenance_revisions: tuple[Revision, Revision]
    operating_policies: dict[str, str]
    document_types: dict[Kind, DocumentType]
    machines: list[Machine] = Field(min_length=6, max_length=6)
    intentional_conflicts: list[Conflict]


@dataclass(frozen=True)
class Document:
    machine: Machine
    kind: Kind
    version: str
    effective_date: date
    status: str
    revision: Revision | None = None
    conflict: Conflict | None = None
    supersedes: str | None = None


def document_id(machine: Machine, kind: Kind, registry: Registry) -> str:
    return f"NOV-{registry.document_types[kind].code}-{machine.machine_id}"


def documents(registry: Registry) -> Iterator[Document]:
    previous, current = registry.maintenance_revisions
    if (previous.status, current.status) != ("superseded", "current") or previous.effective_date >= current.effective_date:
        raise ValueError("Maintenance revisions must progress from superseded to current")

    machines = {machine.machine_id: machine for machine in registry.machines}
    if len(machines) != len(registry.machines):
        raise ValueError("Machine IDs must be unique")

    conflicts: dict[str, Conflict] = {}
    for conflict in registry.intentional_conflicts:
        machine = machines[conflict.machine_id]
        if (
            machine.machine_id in conflicts
            or machine.companion_type != conflict.document_type
            or machine.maintenance_intervals[current.version] == conflict.maintenance_interval
        ):
            raise ValueError(f"Invalid conflict for {machine.machine_id}")
        conflicts[machine.machine_id] = conflict

    for machine in registry.machines:
        incident = machine.incident
        if machine.companion_type == "incident_report" and incident is None:
            raise ValueError(f"Missing incident for {machine.machine_id}")
        if incident and incident.error_code not in {fault.code for fault in machine.errors}:
            raise ValueError(f"Unknown incident fault for {machine.machine_id}")
        if machine.maintenance_intervals[previous.version] == machine.maintenance_intervals[current.version]:
            raise ValueError(f"Expected a revision change for {machine.machine_id}")

        family = document_id(machine, "maintenance", registry)
        yield Document(machine, "equipment_manual", "1.0", current.effective_date, "current")
        yield Document(machine, "maintenance", previous.version, previous.effective_date, previous.status, previous)
        yield Document(
            machine, "maintenance", current.version, current.effective_date, current.status,
            current, supersedes=f"{family}-v{previous.version}",
        )
        yield Document(
            machine, machine.companion_type, "1.0",
            incident.event_date if incident else current.effective_date,
            "issued" if incident else "current", conflict=conflicts.get(machine.machine_id),
        )


def paragraph(text: str, style: ParagraphStyle = BODY) -> Paragraph:
    return Paragraph(escape(text), style)


def table(headers: tuple[str, str], rows: Sequence[tuple[str, str]]) -> Table:
    cells = [[paragraph(label, COLUMN) for label in headers]]
    cells.extend([paragraph(value, CELL) for value in row] for row in rows)
    return Table(cells, colWidths=(151, 332), repeatRows=1, style=TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [PALE, colors.white]),
        ("LINEBELOW", (0, -1), (-1, -1), 0.6, BORDER),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))


def detail_sections(doc: Document, registry: Registry) -> list[Flowable]:
    machine = doc.machine
    previous, current = registry.maintenance_revisions
    interval = machine.maintenance_intervals[current.version]
    family_id = document_id(machine, "maintenance", registry)

    if doc.revision:
        interval = machine.maintenance_intervals[doc.version]
        rows = [
            ("Check interval", f"{interval} simulation cycles"),
            ("Evidence record", doc.revision.record),
        ]
        if doc.supersedes:
            rows.append(("Previous interval", f"{machine.maintenance_intervals[previous.version]} simulation cycles under {doc.supersedes}"))
        return [paragraph("02  Interval and evidence", HEADING), table(("Control", "Revision-specific requirement"), rows)]

    if doc.kind == "equipment_manual":
        rows = [(fault.code, f"{fault.message}. {fault.response}") for fault in machine.errors]
        return [paragraph("02  Simulator messages", HEADING), table(("Error code", "Meaning and simulated response"), rows)]

    if doc.kind == "incident_report" and machine.incident:
        incident = machine.incident
        fault = next(fault for fault in machine.errors if fault.code == incident.error_code)
        return [
            paragraph("02  Event review", HEADING),
            table(("Evidence", "Observed in rehearsal"), [
                ("Event date", incident.event_date.isoformat()),
                ("Simulator message", f"{fault.code}: {fault.message}"),
                ("Observation", incident.observation),
                ("Disposition", incident.disposition),
            ]),
        ]

    if doc.kind == "quality_policy":
        heading = "02  Quality release review"
        rows = [
            ("Review input", "Reference coupon ID and simulated batch record."),
            ("Decision record", "Record the reviewer acknowledgment and retain the evidence with the decision."),
        ]
    else:
        heading = "02  Exercise sequence"
        rows = [
            ("Open session", "Verify the training release token and load the exercise record."),
            ("Close session", "Record the simulated outcome in the exercise log and submit it for review."),
        ]
    reported = doc.conflict.maintenance_interval if doc.conflict else interval
    rows.extend([
        ("Maintenance check interval", f"{reported} simulation cycles"),
        ("Schedule reference", f"{family_id} v{current.version}"),
    ])
    return [paragraph(heading, HEADING), table(("Control", "Requirement"), rows)]


def render(doc: Document, registry: Registry, reference: str) -> tuple[bytes, int]:
    spec = registry.document_types[doc.kind]
    identifier = document_id(doc.machine, doc.kind, registry)
    title = f"{doc.machine.name} | {spec.title}"
    output = BytesIO()
    pages = 0

    def decorate(canvas: Canvas, _template: SimpleDocTemplate) -> None:
        nonlocal pages
        pages = canvas.getPageNumber()
        width, height = A4
        canvas.saveState()
        canvas.setFillColor(colors.white)
        canvas.rect(0, 0, width, height, fill=1, stroke=0)
        canvas.setFillColor(NAVY)
        canvas.rect(0, height - 57, width, 57, fill=1, stroke=0)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 13)
        canvas.drawString(50, height - 33, registry.company)
        canvas.setFont("Helvetica", 9)
        canvas.drawRightString(width - 50, height - 33, f"{identifier}  /  v{doc.version}")
        canvas.setStrokeColor(BORDER)
        canvas.line(50, 67, width - 50, 67)
        canvas.setFillColor(MUTED)
        canvas.setFont("Helvetica-Bold", 8)
        canvas.drawString(50, 50, registry.disclaimer)
        canvas.setFont("Helvetica", 8)
        canvas.drawString(50, 34, f"{registry.classification}  |  {identifier}")
        canvas.drawRightString(width - 50, 34, f"Page {pages}")
        canvas.restoreState()

    story: list[Flowable] = [
        paragraph(spec.title, TITLE),
        paragraph(f"{doc.machine.name}  |  {doc.machine.bay}", SUBTITLE),
        paragraph("01  Document control", HEADING),
        table(("Field", "Controlled value"), [
            ("Document ID", identifier),
            ("Version", doc.version),
            ("Department", spec.department),
            ("Classification", registry.classification),
            ("Effective date", doc.effective_date.isoformat()),
            ("Authorized roles", ", ".join(spec.authorized_roles)),
            ("Status", doc.status.capitalize()),
            ("Fixture reference", reference),
        ]),
        paragraph("Machine profile", HEADING),
        paragraph(doc.machine.purpose),
        table(("Attribute", "Simulated specification"), [
            ("Machine ID", doc.machine.machine_id),
            *doc.machine.specifications.items(),
        ]),
        PageBreak(),
        paragraph(spec.title, TITLE),
        paragraph(f"{doc.machine.name}  |  Practice and review", SUBTITLE),
        *detail_sections(doc, registry),
        paragraph("03  Applicable policies", HEADING),
        table(("Policy ID", "Fictional operating policy"), [
            (code, registry.operating_policies[code]) for code in spec.policy_ids
        ]),
    ]
    pdf = SimpleDocTemplate(
        output, pagesize=A4, leftMargin=50, rightMargin=50, topMargin=82, bottomMargin=80,
        title=title, author=registry.company, subject=f"{identifier} v{doc.version}", invariant=1,
    )
    pdf.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return output.getvalue(), pages


def generate(output_dir: Path) -> int:
    registry_bytes = REGISTRY_PATH.read_bytes()
    registry = Registry.model_validate_json(registry_bytes)
    output_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for doc in documents(registry):
        spec = registry.document_types[doc.kind]
        family = document_id(doc.machine, doc.kind, registry)
        artifact_id = f"{family}-v{doc.version}"
        rng = random.Random(f"{registry.seed}:{artifact_id}")
        reference = f"SIM-{rng.randrange(10**8):08d}"
        content, pages = render(doc, registry, reference)
        filename = f"{artifact_id}.pdf"
        (output_dir / filename).write_bytes(content)
        conflict = doc.conflict
        conflict_details = None
        if conflict:
            current = registry.maintenance_revisions[1]
            target = document_id(doc.machine, "maintenance", registry)
            conflict_details = {
                "field": "maintenance_interval",
                "unit": "simulation cycles",
                "reported_value": conflict.maintenance_interval,
                "canonical_value": doc.machine.maintenance_intervals[current.version],
                "conflicts_with": f"{target}-v{current.version}",
            }
        records.append({
            "artifact_id": artifact_id,
            "document_id": family,
            "file": filename,
            "title": f"{doc.machine.name} | {spec.title}",
            "document_type": doc.kind,
            "machine_id": doc.machine.machine_id,
            "version": doc.version,
            "department": spec.department,
            "classification": registry.classification,
            "effective_date": doc.effective_date.isoformat(),
            "authorized_roles": spec.authorized_roles,
            "status": doc.status,
            "supersedes": doc.supersedes,
            "intentional_conflict": conflict_details,
            "fixture_reference": reference,
            "page_count": pages,
            "sha256": hashlib.sha256(content).hexdigest(),
        })
    manifest = {
        "schema_version": 1,
        "corpus_version": registry.corpus_version,
        "company": registry.company,
        "fictional": True,
        "disclaimer": registry.disclaimer,
        "seed": registry.seed,
        "registry_sha256": hashlib.sha256(registry_bytes).hexdigest(),
        "document_count": len(records),
        "documents": records,
    }
    (output_dir / "manifest.json").write_bytes((json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
    return len(records)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_DIR, help="directory for PDFs and manifest")
    args = parser.parse_args()
    count = generate(args.output_dir)
    print(f"Generated {count} fictional PDFs and manifest.json in {args.output_dir}")


if __name__ == "__main__":
    main()
