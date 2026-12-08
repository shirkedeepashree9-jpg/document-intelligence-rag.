import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from .report import CLASSES, export, load_rows
from .runner import SEED, STRATEGIES, dataset, environment, run_worker


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark Nova RAG on its fixed labeled corpus.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("retrieval", "full"):
        command = commands.add_parser(name)
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--split", choices=("development", "test", "all"), required=True)
        command.add_argument("--ollama-url", default=os.environ.get("NOVA_OLLAMA_URL", "http://127.0.0.1:11434"))
        command.add_argument("--unload-local-models", action="store_true", help="unload the benchmark models on an isolated local server before probes")
        if name == "full":
            command.add_argument("--judge-model", help="optional installed local Ollama judge tag")
            command.add_argument("--ragas-export", action="store_true")
    worker = commands.add_parser("worker", help=argparse.SUPPRESS)
    worker.add_argument("output", type=Path)
    worker.add_argument("strategy", choices=STRATEGIES)
    report = commands.add_parser("report", help="regenerate summaries or import reviewed/local Ragas scores")
    report.add_argument("output", type=Path)
    report.add_argument("--human-scores", type=Path)
    report.add_argument("--ragas-scores", type=Path)
    args = parser.parse_args()
    if args.command == "worker":
        run_worker(args.output, args.strategy)
        return 0
    if args.command == "report":
        export(args.output, human=args.human_scores, ragas=args.ragas_scores)
        return 0

    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    config = {
        "protocol_version": 1, "mode": args.command, "split": args.split,
        "top_k": 5, "candidate_k": 20, "fusion_constant": 60, "seed": SEED,
        "ollama_url": args.ollama_url, "unload_local_models": args.unload_local_models,
        "judge_model": getattr(args, "judge_model", None),
        "ragas_export": getattr(args, "ragas_export", False),
        "generation_model": "qwen2.5:1.5b", "max_attempts": 2, "prompt_byte_limit": 7000,
        "temperature": 0, "generation_context_tokens": 8192, "generation_max_tokens": 320,
        "collection": "nova_minilm_v1", "strategies": STRATEGIES,
    }
    (output / "experiment.json").write_text(json.dumps(environment(config), indent=2) + "\n", encoding="utf-8")
    exit_codes = {}
    for strategy in STRATEGIES:
        print(f"Starting {args.command}: {strategy}", flush=True)
        with (output / f"worker-{strategy}.log").open("w", encoding="utf-8") as log:
            result = subprocess.run(
                [sys.executable, "-m", "nova_docintel.benchmark", "worker", str(output), strategy],
                stdout=log, stderr=subprocess.STDOUT, check=False,
            )
        exit_codes[strategy] = result.returncode
        print(f"Finished {strategy}: worker exit {result.returncode}", flush=True)

    rows = load_rows(output)
    expected = dataset(args.split)
    completed = {(row["strategy"], row["question_id"]) for row in rows if row["question_id"] is not None}
    missing = [
        {"strategy": strategy, "question_id": row["question_id"], "phase": "warm", "split": row["split"],
         "category": row["category"], "expected_behavior": row["expected_behavior"],
         "metrics": {family: {} for family in CLASSES}, "missing": {"request": "worker_incomplete"},
         "errors": [{"stage": "worker", "type": "missing_request", "exit_code": exit_codes[strategy]}]}
        for strategy in STRATEGIES for row in expected if (strategy, row["question_id"]) not in completed
    ]
    (output / "missing-requests.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in missing), encoding="utf-8"
    )
    export(output)
    print(f"Saved {len(completed)} measured requests and {len(missing)} missing requests in {output}")
    return int(bool(missing) or any(exit_codes.values()))


if __name__ == "__main__":
    raise SystemExit(main())
