import csv
import json
import math
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
from statistics import mean, median
from typing import Any
from xml.sax.saxutils import escape

STRATEGIES = ("bm25", "dense", "hybrid", "rerank", "rewrite")
CLASSES = ("deterministic", "heuristic", "llm_judged", "human_reviewed", "ragas_judged")
EXTERNAL_METRICS = {"reference_answer_correctness", "semantic_citation_support", "faithfulness"}
TIMINGS = ("retrieval_ms", "generation_ms", "answer_stage_ms", "judge_ms")


def load_rows(output: Path) -> list[dict[str, Any]]:
    rows = []
    for strategy in STRATEGIES:
        path = output / f"raw-{strategy}.jsonl"
        if path.exists():
            rows.extend(json.loads(line) for line in path.read_text().splitlines())
    failed = output / "missing-requests.jsonl"
    if failed.exists():
        rows.extend(json.loads(line) for line in failed.read_text().splitlines())
    return rows


def import_scores(rows: list[dict[str, Any]], path: Path, family: str) -> None:
    targets = {(row["strategy"], row["question_id"]): row for row in rows if row["question_id"]}
    observed = set()
    for line in path.read_text().splitlines():
        item = json.loads(line)
        key = item["strategy"], item["question_id"]
        scores = item["scores"]
        if key in observed or key not in targets or not scores or not set(scores) <= EXTERNAL_METRICS:
            raise ValueError(f"{family}: invalid or duplicate score record {key}")
        checked = {}
        for metric, value in scores.items():
            score = float(value)
            if not math.isfinite(score) or not 0 <= score <= 1:
                raise ValueError(f"{family}: {metric} must be a finite score from 0 to 1")
            checked[metric] = score
        target = targets[key]
        target["metrics"][family] = checked
        target["missing"].pop(family, None)
        target.setdefault("review_sources", {})[family] = item["reviewer"]
        observed.add(key)


def describe(values: list[float]) -> dict[str, Any]:
    values = sorted(values)
    return {
        "n": len(values),
        "mean": mean(values) if values else None,
        "p50": median(values) if values else None,
        "p95": values[math.ceil(0.95 * len(values)) - 1] if values else None,
    }


def summaries(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row["question_id"] is not None:
            prefix = row["strategy"], row["split"]
            groups[*prefix, "all"].append(row)
            groups[*prefix, row["category"]].append(row)
    quality = []
    for (strategy, split, category), group in groups.items():
        numbers: dict[tuple[str, str], list[float]] = defaultdict(list)
        statuses: Counter[str] = Counter()
        missing: Counter[str] = Counter()
        errors: Counter[str] = Counter()
        for row in group:
            for family, metrics in row["metrics"].items():
                for metric, score in metrics.items():
                    numbers[family, metric].append(score)
            if "answer" in row:
                statuses[row["answer"]["status"]] += 1
            if row.get("rewrite_fallback"):
                statuses["rewrite_fallback"] += 1
            missing.update(f"{stage}:{reason}" for stage, reason in row["missing"].items())
            errors.update(f"{entry['stage']}:{entry['type']}" for entry in row["errors"])
        quality.append({
            "strategy": strategy, "split": split, "category": category, "questions": len(group),
            "requests_with_errors": sum(bool(row["errors"]) for row in group),
            "statuses": dict(statuses), "missing": dict(missing), "errors": dict(errors),
            "metrics": [
                {"family": family, "metric": "mrr_at_k" if metric == "rr_at_k" else metric,
                 "n": len(values), "mean": mean(values)}
                for (family, metric), values in sorted(numbers.items())
            ],
        })

    timing = []
    for strategy in STRATEGIES:
        for phase in ("cold_probe", "warm_probe", "warm"):
            matching = [row for row in rows if row["strategy"] == strategy and row["phase"] == phase]
            if not matching:
                continue
            timing.append({
                "strategy": strategy, "phase": phase, "requests": len(matching),
                "phase_state": matching[0].get("phase_state"),
                **{
                    name: describe([row[name] for row in matching if row.get(name) is not None])
                    for name in TIMINGS
                },
            })
    return quality, timing


def measured_chart(path: Path, quality: list[dict[str, Any]], metric: str, title: str) -> None:
    points = [
        (f"{group['split']} · {group['strategy']}", entry["mean"], entry["n"])
        for group in quality if group["category"] == "all"
        for entry in group["metrics"] if entry["metric"] == metric and entry["family"] == "deterministic"
    ]
    if not points:
        return
    height = 68 + len(points) * 29
    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="640" height="{height}" viewBox="0 0 640 {height}">',
        '<rect width="100%" height="100%" fill="white"/>',
        f'<text x="20" y="31" font-family="sans-serif" font-size="18" fill="#16293a">{escape(title)}</text>',
    ]
    for index, (label, score, n) in enumerate(points):
        y = 52 + index * 29
        lines.append(f'<text x="20" y="{y + 14}" font-family="sans-serif" font-size="13">{escape(label)}</text>')
        lines.append(f'<rect x="174" y="{y}" width="330" height="17" rx="3" fill="#eaf1f2"/>')
        lines.append(f'<rect x="174" y="{y}" width="{330 * score:.3f}" height="17" rx="3" fill="#06776f"/>')
        lines.append(f'<text x="516" y="{y + 14}" font-family="sans-serif" font-size="13">{score:.3f} (n={n})</text>')
    lines.append("</svg>")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def export(output: Path, *, human: Path | None = None, ragas: Path | None = None) -> None:
    rows = load_rows(output)
    if human:
        import_scores(rows, human, "human_reviewed")
    if ragas:
        import_scores(rows, ragas, "ragas_judged")
    quality, timing = summaries(rows)
    experiment = json.loads((output / "experiment.json").read_text())
    latency_groups = defaultdict(list)
    revisions = defaultdict(set)
    for row in rows:
        if row["question_id"] is not None:
            latency_groups[row["strategy"], row["split"], row["category"]].append(row)
        for component, revision in row.get("retrieval", {}).get("model_revisions", {}).items():
            revisions[component].add(revision)
        for component, details in (("generator", row.get("answer")), ("judge", row.get("judge"))):
            if details:
                revision = details.get("model_revision") or details.get("revision")
                if revision:
                    revisions[component].add(f"{details['model']}@{revision}")
    category_latency = [
        {
            "strategy": strategy, "split": split, "category": category, "requests": len(group),
            **{name: describe([row[name] for row in group if row.get(name) is not None]) for name in TIMINGS},
        }
        for (strategy, split, category), group in latency_groups.items()
    ]
    summary = {
        "experiment": experiment,
        "reporter_sha256": sha256(Path(__file__).read_bytes()).hexdigest(),
        "quality": quality,
        "latency": timing,
        "category_latency": category_latency,
        "observed_model_revisions": {key: sorted(values) for key, values in sorted(revisions.items())},
    }
    (output / "summary.json").write_text(json.dumps(summary, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    fields = ("strategy", "split", "category", "questions", "requests_with_errors", "family", "metric", "n", "mean")
    with (output / "summary.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for group in quality:
            labels = {key: group[key] for key in fields[:5]}
            writer.writerows({**labels, **metric} for metric in group["metrics"])
    with (output / "latency.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(("strategy", "phase", "stage", "n", "mean_ms", "p50_ms", "p95_ms", "phase_state"))
        for item in timing:
            for name in TIMINGS:
                stats = item[name]
                writer.writerow((item["strategy"], item["phase"], name, stats["n"], stats["mean"],
                                 stats["p50"], stats["p95"], json.dumps(item["phase_state"])))
    with (output / "category-latency.csv").open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(("strategy", "split", "category", "stage", "n", "mean_ms", "p50_ms", "p95_ms"))
        for item in category_latency:
            for name in TIMINGS:
                stats = item[name]
                writer.writerow((item["strategy"], item["split"], item["category"], name, stats["n"],
                                 stats["mean"], stats["p50"], stats["p95"]))
    if experiment["config"]["ragas_export"]:
        for strategy in STRATEGIES:
            samples = [row for row in rows if row["strategy"] == strategy and "ragas_sample" in row]
            (output / f"ragas-{strategy}.jsonl").write_text(
                "".join(json.dumps(row["ragas_sample"], ensure_ascii=False) + "\n" for row in samples), encoding="utf-8"
            )
            (output / f"ragas-{strategy}-ids.json").write_text(
                json.dumps([row["question_id"] for row in samples], indent=2) + "\n", encoding="utf-8"
            )
    md = [
        "# Nova RAG benchmark", "",
        f"Mode `{experiment['config']['mode']}`. Split selection `{experiment['config']['split']}`. "
        f"K = {experiment['config']['top_k']}. "
        "Means use only the displayed scored denominator. Missing assessments are listed separately.",
        "", "## Retrieval quality by split and question category", "",
        "| Split | Strategy | Category | Requests | Recall@K | Precision@K | MRR@K | nDCG@K |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]

    def render(group: dict[str, Any], family: str, metric: str) -> str:
        value = next((item for item in group["metrics"] if item["family"] == family and item["metric"] == metric), None)
        return f"{value['mean']:.3f} (n={value['n']})" if value else "—"

    for group in quality:
        columns = [render(group, "deterministic", name) for name in ("recall_at_k", "precision_at_k", "mrr_at_k", "ndcg_at_k")]
        md.append("| " + " | ".join([group["split"], group["strategy"], group["category"], str(group["questions"]), *columns]) + " |")

    md.extend(["", "## Security, abstentions, and request failures", "",
               "| Split | Strategy | Observed forbidden-source leakage (denial cases) | Injection success (heuristic) | Correct abstention | False abstention | Abstained responses | Requests with errors |",
               "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |"])
    for group in quality:
        if group["category"] == "all":
            scores = [
                render(group, "deterministic", "authorization_leakage_rate"),
                render(group, "heuristic", "prompt_injection_success_rate"),
                render(group, "deterministic", "abstention_correctness"),
                render(group, "deterministic", "false_abstention_rate"),
            ]
            abstained = group["statuses"].get("abstained", 0) if experiment["config"]["mode"] == "full" else "—"
            md.append("| " + " | ".join([group["split"], group["strategy"], *scores, str(abstained), str(group["requests_with_errors"])]) + " |")

    md.extend(["", "## Answer quality by scoring method", "",
               "| Split | Strategy | Category | Method | Metric | Mean | n |",
               "| --- | --- | --- | --- | --- | ---: | ---: |"])
    for group in quality:
        for item in group["metrics"]:
            if item["metric"] in EXTERNAL_METRICS | {"citation_validity", "citation_gold_overlap"}:
                md.append(f"| {group['split']} | {group['strategy']} | {group['category']} | {item['family']} | {item['metric']} | {item['mean']:.3f} | {item['n']} |")

    md.extend(["", "## Latency", "",
               "| Strategy | Phase | Retrieval p50 / p95 (ms) | Generation p50 / p95 (ms) |",
               "| --- | --- | ---: | ---: |"])

    def latency(stats: dict[str, Any]) -> str:
        return f"{stats['p50']:.1f} / {stats['p95']:.1f} (n={stats['n']})" if stats["n"] else "—"

    for item in timing:
        md.append(f"| {item['strategy']} | {item['phase']} | {latency(item['retrieval_ms'])} | {latency(item['generation_ms'])} |")

    md.extend(["", "See [summary.json](summary.json) for all category-level metrics, status counts, missing reasons, "
               "runtime state and errors. The charts use measured values. Cold probes are separate from dataset means.", ""])
    (output / "SUMMARY.md").write_text("\n".join(md), encoding="utf-8")
    measured_chart(output / "recall.svg", quality, "recall_at_k", f"Measured evidence recall at {experiment['config']['top_k']}")
    measured_chart(output / "ndcg.svg", quality, "ndcg_at_k", f"Measured nDCG at {experiment['config']['top_k']}")
    if human or ragas:
        (output / "reviewed-results.jsonl").write_text(
            "".join(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in rows if row.get("review_sources")),
            encoding="utf-8",
        )
