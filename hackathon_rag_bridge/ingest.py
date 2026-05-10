"""CLI and library entry point for indexing textbooks through RAGFlow."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from .ragflow_client import (
    DEFAULT_CHUNK_METHOD,
    DEFAULT_PARSER_CONFIG,
    RAGFlowClient,
    dump_json,
)


DEFAULT_STATE_PATH = ".hackathon_rag_bridge_state.json"


def state_path() -> Path:
    return Path(os.getenv("RAG_BRIDGE_STATE_PATH") or DEFAULT_STATE_PATH)


def index_files(
    *,
    dataset_name: str,
    files: list[str],
    base_url: str | None = None,
    api_key: str | None = None,
    embedding_model: str | None = None,
    parser_config: dict[str, Any] | None = None,
    parse_timeout_seconds: int = 1800,
    reuse_dataset: bool = True,
    chat_name: str | None = None,
    output: str | None = None,
) -> dict[str, Any]:
    client = RAGFlowClient(base_url=base_url, api_key=api_key)
    dataset = client.ensure_dataset(
        dataset_name,
        reuse=reuse_dataset,
        chunk_method=DEFAULT_CHUNK_METHOD,
        parser_config=parser_config or DEFAULT_PARSER_CONFIG,
        embedding_model=embedding_model,
    )
    dataset_id = dataset["id"]

    uploaded_docs = client.upload_documents(dataset_id, files)
    document_ids = [doc["id"] for doc in uploaded_docs if doc.get("id")]
    if document_ids:
        client.parse_documents(dataset_id, document_ids)
        parsed_docs = client.wait_for_documents(
            dataset_id,
            document_ids,
            timeout_seconds=parse_timeout_seconds,
        )
    else:
        parsed_docs = []

    chunks = client.collect_dataset_chunks(dataset_id)
    chat = client.ensure_chat(dataset_id, name=chat_name or f"{dataset_name}_rag_assistant")
    result = {
        "dataset": dataset,
        "dataset_id": dataset_id,
        "documents": parsed_docs or uploaded_docs,
        "document_ids": document_ids,
        "chat": chat,
        "chat_id": chat.get("id"),
        "chunk_count": len(chunks),
        "chunks": chunks,
        "parser_config": parser_config or DEFAULT_PARSER_CONFIG,
    }

    dump_json(state_path(), {k: v for k, v in result.items() if k != "chunks"})
    if output:
        dump_json(output, result)
    return result


def _parser_config_arg(value: str | None) -> dict[str, Any] | None:
    if not value:
        return None
    return json.loads(value)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Index textbooks through RAGFlow and export normalized chunks.")
    parser.add_argument("--dataset-name", required=True)
    parser.add_argument("--files", nargs="+", required=True, help="Local textbook files to upload.")
    parser.add_argument("--base-url", default=None, help="Defaults to RAGFLOW_BASE_URL or http://127.0.0.1:9380.")
    parser.add_argument("--api-key", default=None, help="Defaults to RAGFLOW_API_KEY.")
    parser.add_argument("--embedding-model", default=None)
    parser.add_argument("--parser-config-json", default=None)
    parser.add_argument("--parse-timeout-seconds", type=int, default=1800)
    parser.add_argument("--fresh-dataset", action="store_true", help="Create a new dataset instead of reusing by name.")
    parser.add_argument("--chat-name", default=None)
    parser.add_argument("--output", default=None, help="Optional JSON file for normalized chunk export.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result = index_files(
        dataset_name=args.dataset_name,
        files=args.files,
        base_url=args.base_url,
        api_key=args.api_key,
        embedding_model=args.embedding_model,
        parser_config=_parser_config_arg(args.parser_config_json),
        parse_timeout_seconds=args.parse_timeout_seconds,
        reuse_dataset=not args.fresh_dataset,
        chat_name=args.chat_name,
        output=args.output,
    )
    print(
        json.dumps(
            {
                "dataset_id": result["dataset_id"],
                "chat_id": result["chat_id"],
                "documents": len(result["documents"]),
                "chunks": result["chunk_count"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
