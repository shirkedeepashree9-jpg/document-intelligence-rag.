import argparse
import json
import os
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

from qdrant_client.http.exceptions import ApiException

from nova_docintel.answers.provider import DEFAULT_MODEL, OllamaProvider
from nova_docintel.answers.service import GroundedAnswerService
from nova_docintel.embeddings.cache import CachedEmbeddings
from nova_docintel.embeddings.provider import MiniLMProvider

from .contracts import AccessScope, SearchRequest
from .dense import DenseIndex, connect_qdrant
from .reranker import CrossEncoderReranker
from .rewrite import OllamaRewriter
from .snapshot import read_snapshot
from .strategies import StrategyRetriever

ROOT = Path(__file__).resolve().parents[3]
LOCAL = ROOT / "data/local"


def add_search_arguments(search: argparse.ArgumentParser, *, default_strategy: str) -> None:
    search.add_argument("query")
    search.add_argument("--strategy", choices=("bm25", "dense", "hybrid", "rerank", "rewrite"), default=default_strategy)
    search.add_argument("--top-k", type=int, default=5)
    search.add_argument("--candidate-k", type=int, default=20)
    search.add_argument("--fusion-constant", type=float, default=60)
    search.add_argument("--role", action="append", required=True)
    search.add_argument("--classification", action="append", default=None)
    search.add_argument("--document-id")
    search.add_argument("--version")
    search.add_argument("--include-history", action="store_true")
    search.add_argument("--reranker-path", type=Path, default=LOCAL / "reranker")
    search.add_argument("--ollama-url", default=os.environ.get("NOVA_OLLAMA_URL", "http://127.0.0.1:11434"))
    search.add_argument("--trace-file", type=Path, help="append the result as JSONL")


def main() -> int:
    parser = argparse.ArgumentParser(description="Index, search, and answer questions about Nova's synthetic corpus.")
    parser.add_argument("--model-dir", type=Path, default=LOCAL / "minilm")
    parser.add_argument("--cache", type=Path, default=LOCAL / "embeddings.sqlite3")
    parser.add_argument("--qdrant-path", type=Path, default=LOCAL / "qdrant")
    parser.add_argument("--qdrant-url", default=os.environ.get("NOVA_QDRANT_URL"))
    parser.add_argument("--collection", default="nova_minilm_v1")
    parser.add_argument("--batch-size", type=int, default=16)
    commands = parser.add_subparsers(dest="command", required=True)
    index = commands.add_parser("index")
    index.add_argument("--db", type=Path, default=LOCAL / "ingestion.sqlite3")
    add_search_arguments(commands.add_parser("search"), default_strategy="dense")
    answer = commands.add_parser("answer")
    add_search_arguments(answer, default_strategy="hybrid")
    answer.add_argument("--llm-model", default=os.environ.get("NOVA_LLM_MODEL", DEFAULT_MODEL))
    answer.add_argument("--llm-timeout", type=float, default=25.0)
    answer.add_argument("--max-attempts", type=int, default=2)
    remove = commands.add_parser("delete")
    remove.add_argument("document_id")
    remove.add_argument("--version")
    args = parser.parse_args()
    provider = MiniLMProvider(args.model_dir)
    try:
        with (
            closing(CachedEmbeddings(args.cache, provider, batch_size=args.batch_size)) as embeddings,
            closing(connect_qdrant(args.qdrant_path, args.qdrant_url, os.environ.get("NOVA_QDRANT_API_KEY"))) as client,
        ):
            dense = DenseIndex(client, args.collection, embeddings)
            if args.command == "index":
                report = dense.sync(read_snapshot(args.db))
                print(report.model_dump_json())
            elif args.command == "delete":
                print(json.dumps({"removed": dense.delete_document(args.document_id, version=args.version)}))
            else:
                access = AccessScope(
                    roles=frozenset(args.role),
                    classifications=frozenset(args.classification or ["Synthetic training data"]),
                )
                retriever = StrategyRetriever(
                    dense,
                    reranker=CrossEncoderReranker(args.reranker_path, args.batch_size) if args.strategy == "rerank" else None,
                    rewriter=OllamaRewriter(args.ollama_url) if args.strategy == "rewrite" else None,
                )
                request = SearchRequest(
                    query=args.query, access=access, strategy=args.strategy, top_k=args.top_k,
                    candidate_k=args.candidate_k, fusion_constant=args.fusion_constant,
                    document_id=args.document_id, version=args.version, include_history=args.include_history,
                )
                if args.command == "answer":
                    llm = OllamaProvider(args.llm_model, base_url=args.ollama_url, timeout=args.llm_timeout)
                    result = GroundedAnswerService(retriever, llm, max_attempts=args.max_attempts).answer(request)
                else:
                    result = retriever.search(request)
                if args.trace_file is not None:
                    with args.trace_file.open("a", encoding="utf-8") as trace:
                        trace.write(result.model_dump_json() + "\n")
                print(result.model_dump_json(indent=2))
    except (ApiException, OSError, RuntimeError, ValueError, sqlite3.Error) as exc:
        print(f"Vector operation failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
