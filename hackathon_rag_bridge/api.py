"""Tiny HTTP sidecar exposing the hackathon RAG endpoints."""

from __future__ import annotations

import json
import mimetypes
import os
import cgi
import re
import time
import threading
import traceback
import uuid
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .ingest import index_files, state_path
from .metadata import normalize_query_result
from .p0_engine import (
    architecture_markdown,
    build_knowledge_graph,
    compress_chunks,
    generate_report,
    get_chunks,
    integrate_graph,
    teacher_dialogue,
)
from .ragflow_client import (
    DEFAULT_CHUNK_METHOD,
    DEFAULT_PARSER_CONFIG,
    RAGFlowBridgeError,
    RAGFlowClient,
    dump_json,
    load_json,
)


STATIC_DIR = Path(__file__).resolve().parent / "static"
UPLOAD_DIR = Path(".hackathon_uploads")
JOBS: dict[str, dict[str, Any]] = {}
JOBS_LOCK = threading.Lock()
PAGE_RANGE_RE = re.compile(r"Page\((\d+)~(\d+)\)")


def _estimate_pdf_pages(path: str) -> int | None:
    target = Path(path)
    if target.suffix.lower() != ".pdf" or not target.is_file():
        return None
    try:
        raw = target.read_bytes()
    except OSError:
        return None
    # Good enough for progress display; RAGFlow remains the source of truth for parsing.
    patterns = [
        rb"/Type\s*/Page\b",
        rb"/Count\s+(\d+)",
    ]
    counts: list[int] = []
    page_count = len(re.findall(patterns[0], raw))
    if page_count:
        counts.append(page_count)
    for match in re.findall(patterns[1], raw):
        try:
            value = int(match)
        except ValueError:
            continue
        if value > 0:
            counts.append(value)
    if not counts:
        return None
    return max(counts)


def _doc_progress_page(doc: dict[str, Any], total_pages: int | None) -> int:
    if str(doc.get("run") or "").upper() == "DONE":
        return total_pages or 0
    msg = str(doc.get("progress_msg") or "")
    ranges = PAGE_RANGE_RE.findall(msg)
    if ranges:
        current = max(int(end) for _, end in ranges)
        if total_pages:
            return min(current, total_pages)
        return current
    try:
        progress = float(doc.get("progress") or 0)
    except (TypeError, ValueError):
        progress = 0
    if total_pages:
        return max(0, min(total_pages, int(total_pages * max(progress, 0))))
    return 0


def _progress_payload(docs: list[dict[str, Any]], page_totals: dict[str, int | None]) -> dict[str, Any]:
    inferred_totals = dict(page_totals)
    for doc in docs:
        doc_id = str(doc.get("id") or "")
        if inferred_totals.get(doc_id):
            continue
        msg = str(doc.get("progress_msg") or "")
        ranges = PAGE_RANGE_RE.findall(msg)
        if ranges:
            inferred_totals[doc_id] = max(int(end) for _, end in ranges)

    total_pages = sum(page for page in inferred_totals.values() if page)
    current_pages = 0
    documents = []
    for doc in docs:
        doc_id = str(doc.get("id") or "")
        total = inferred_totals.get(doc_id)
        current = _doc_progress_page(doc, total)
        current_pages += current
        documents.append(
            {
                "id": doc_id,
                "name": doc.get("name") or doc.get("location"),
                "run": doc.get("run"),
                "progress": doc.get("progress"),
                "progress_msg": doc.get("progress_msg"),
                "current_page": current,
                "total_pages": total,
                "chunk_count": doc.get("chunk_count"),
            }
        )
    percent = (current_pages / total_pages) if total_pages else 0
    if not percent:
        doc_progress_values: list[float] = []
        for doc in docs:
            try:
                value = float(doc.get("progress") or 0)
            except (TypeError, ValueError):
                value = 0
            if value > 0:
                doc_progress_values.append(value)
        if doc_progress_values:
            percent = sum(doc_progress_values) / len(doc_progress_values)
    return {
        "current_pages": current_pages,
        "total_pages": total_pages or None,
        "percent": round(max(0, min(percent, 1)), 4),
        "documents": documents,
    }


def _json_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False).encode("utf-8")


class RAGBridgeHandler(BaseHTTPRequestHandler):
    server_version = "HackathonRAGBridge/0.1"

    def do_OPTIONS(self) -> None:
        self._send_json({"ok": True})

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        try:
            if path in {"/", "/index.html"}:
                self._send_file(STATIC_DIR / "index.html")
                return
            if path.startswith("/static/"):
                self._send_file(STATIC_DIR / path.removeprefix("/static/"))
                return
            if path == "/api/rag/status":
                self._handle_status()
                return
            if path.startswith("/api/jobs/"):
                self._handle_job_status(path.rsplit("/", 1)[-1])
                return
            if path == "/api/rag/chunks":
                self._send_json({"chunks": get_chunks()})
                return
            if path == "/api/graph":
                self._send_json(build_knowledge_graph())
                return
            if path == "/api/integration":
                self._send_json(integrate_graph())
                return
            if path == "/api/compression":
                self._send_json(compress_chunks())
                return
            if path == "/api/report":
                self._send_json(generate_report())
                return
            if path == "/api/architecture":
                self._send_json({"markdown": architecture_markdown()})
                return
            self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        except RAGFlowBridgeError as exc:
            self._send_json({"error": str(exc), "payload": exc.payload}, HTTPStatus.BAD_GATEWAY)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            if path == "/api/rag/index":
                body = self._read_json()
                self._handle_index(body)
            elif path == "/api/rag/index-async":
                body = self._read_json()
                self._handle_index_async(body)
            elif path == "/api/rag/query":
                body = self._read_json()
                self._handle_query(body)
            elif path == "/api/rag/upload-index":
                self._handle_upload_index()
            elif path == "/api/rag/upload-index-async":
                self._handle_upload_index_async()
            elif path == "/api/integration/teacher":
                body = self._read_json()
                self._send_json(teacher_dialogue(str(body.get("message") or "")))
            elif path == "/api/report":
                self._send_json(generate_report())
            else:
                self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        except RAGFlowBridgeError as exc:
            self._send_json({"error": str(exc), "payload": exc.payload}, HTTPStatus.BAD_GATEWAY)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def log_message(self, format: str, *args: Any) -> None:
        if os.getenv("RAG_BRIDGE_QUIET"):
            return
        super().log_message(format, *args)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length == 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError("Request body must be valid JSON.") from exc
        if not isinstance(data, dict):
            raise ValueError("Request body must be a JSON object.")
        return data

    def _send_json(self, payload: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
        raw = _json_bytes(payload)
        self.send_response(int(status))
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.end_headers()
        self.wfile.write(raw)

    def _send_file(self, path: Path) -> None:
        target = path.resolve()
        root = STATIC_DIR.resolve()
        if not str(target).startswith(str(root)) or not target.is_file():
            self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
            return
        raw = target.read_bytes()
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        self.send_response(int(HTTPStatus.OK))
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_multipart_files(self) -> list[str]:
        content_type = self.headers.get("Content-Type", "")
        if "multipart/form-data" not in content_type:
            raise ValueError("Request must be multipart/form-data.")
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        form = cgi.FieldStorage(
            fp=self.rfile,
            headers=self.headers,
            environ={
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": content_type,
                "CONTENT_LENGTH": self.headers.get("Content-Length", "0"),
            },
        )
        files: list[str] = []
        fields = form["files"] if "files" in form else []
        if not isinstance(fields, list):
            fields = [fields]
        for field in fields:
            if not getattr(field, "filename", None):
                continue
            filename = Path(field.filename).name
            target = UPLOAD_DIR / filename
            if target.exists():
                stem = target.stem
                suffix = target.suffix
                target = UPLOAD_DIR / f"{stem}_{int(time.time() * 1000)}{suffix}"
            with target.open("wb") as handle:
                while True:
                    chunk = field.file.read(1024 * 1024)
                    if not chunk:
                        break
                    handle.write(chunk)
            files.append(str(target))
        if not files:
            raise ValueError("No uploaded files found.")
        return files

    def _handle_status(self) -> None:
        state = load_json(state_path())
        dataset_id = state.get("dataset_id") or os.getenv("RAGFLOW_DATASET_ID")
        live: dict[str, Any] = {}
        if dataset_id and os.getenv("RAGFLOW_API_KEY"):
            try:
                client = RAGFlowClient(base_url=os.getenv("RAGFLOW_BASE_URL") or state.get("base_url"))
                docs = client.iter_documents(dataset_id)
                live = {
                    "document_count": len(docs),
                    "chunk_count": sum(int(doc.get("chunk_count") or 0) for doc in docs),
                    "documents": docs,
                }
            except Exception as exc:
                live = {"warning": str(exc)}
        self._send_json(
            {
                "dataset_id": dataset_id,
                "chat_id": state.get("chat_id") or os.getenv("RAGFLOW_CHAT_ID"),
                "state_path": str(state_path()),
                "indexed": bool(dataset_id),
                "state": state,
                "live": live,
            }
        )

    def _handle_job_status(self, job_id: str) -> None:
        with JOBS_LOCK:
            job = JOBS.get(job_id)
            if not job:
                self._send_json({"error": "job not found"}, HTTPStatus.NOT_FOUND)
                return
            self._send_json(dict(job))

    def _start_index_job(self, *, files: list[str], body: dict[str, Any] | None = None) -> dict[str, Any]:
        body = body or {}
        job_id = uuid.uuid4().hex
        job = {
            "job_id": job_id,
            "status": "queued",
            "message": "Index job queued.",
            "files": files,
            "created_at": time.time(),
            "updated_at": time.time(),
        }
        with JOBS_LOCK:
            JOBS[job_id] = job

        worker = threading.Thread(target=self._run_index_job, args=(job_id, files, body), daemon=True)
        worker.start()
        return job

    @staticmethod
    def _update_job(job_id: str, **updates: Any) -> None:
        with JOBS_LOCK:
            job = JOBS.get(job_id)
            if not job:
                return
            job.update(updates)
            job["updated_at"] = time.time()

    def _run_index_job(self, job_id: str, files: list[str], body: dict[str, Any]) -> None:
        self._update_job(job_id, status="running", message="Preparing RAGFlow dataset.", progress={"percent": 0})
        try:
            parser_config = body.get("parser_config")
            if isinstance(parser_config, str):
                parser_config = json.loads(parser_config)
            parser_config = parser_config or DEFAULT_PARSER_CONFIG
            dataset_name = body.get("dataset_name") or "hackathon_textbooks"
            client = RAGFlowClient(base_url=body.get("base_url"), api_key=body.get("api_key"))
            dataset = client.ensure_dataset(
                dataset_name,
                reuse=bool(body.get("reuse_dataset", True)),
                chunk_method=DEFAULT_CHUNK_METHOD,
                parser_config=parser_config,
                embedding_model=body.get("embedding_model"),
            )
            dataset_id = dataset["id"]
            self._update_job(job_id, message="Uploading documents to RAGFlow.", dataset_id=dataset_id)

            uploaded_docs = client.upload_documents(dataset_id, files)
            document_ids = [doc["id"] for doc in uploaded_docs if doc.get("id")]
            page_totals: dict[str, int | None] = {}
            for doc, file_path in zip(uploaded_docs, files, strict=False):
                doc_id = str(doc.get("id") or "")
                if doc_id:
                    page_totals[doc_id] = _estimate_pdf_pages(file_path)

            self._update_job(
                job_id,
                message="Parsing documents.",
                document_ids=document_ids,
                progress={
                    "current_pages": 0,
                    "total_pages": sum(page for page in page_totals.values() if page) or None,
                    "percent": 0,
                    "documents": [
                        {
                            "id": str(doc.get("id") or ""),
                            "name": doc.get("name") or doc.get("location"),
                            "current_page": 0,
                            "total_pages": page_totals.get(str(doc.get("id") or "")),
                        }
                        for doc in uploaded_docs
                    ],
                },
            )

            parsed_docs: list[dict[str, Any]] = []
            if document_ids:
                client.parse_documents(dataset_id, document_ids)
                deadline = time.time() + int(body.get("parse_timeout_seconds") or 1800)
                pending = set(document_ids)
                final_docs: dict[str, dict[str, Any]] = {}
                terminal = {"DONE", "FAIL", "CANCEL"}
                while pending:
                    if time.time() > deadline:
                        raise RAGFlowBridgeError(f"Timed out waiting for parsing: {sorted(pending)}")
                    current_docs = []
                    for document_id in list(pending):
                        docs, _ = client.list_documents(dataset_id, document_id=document_id)
                        if not docs:
                            continue
                        doc = docs[0]
                        current_docs.append(doc)
                        run = str(doc.get("run") or "").upper()
                        if run in terminal:
                            final_docs[document_id] = doc
                            pending.remove(document_id)
                    latest_by_id: dict[str, dict[str, Any]] = {}
                    for doc in list(final_docs.values()) + current_docs:
                        doc_id = str(doc.get("id") or "")
                        if doc_id:
                            latest_by_id[doc_id] = doc
                    all_docs = list(latest_by_id.values())
                    progress = _progress_payload(all_docs, page_totals)
                    self._update_job(
                        job_id,
                        message=f"Parsing documents: {progress['current_pages']}/{progress['total_pages'] or '?'} pages.",
                        progress=progress,
                    )
                    failed = [doc for doc in final_docs.values() if str(doc.get("run")).upper() != "DONE"]
                    if failed:
                        raise RAGFlowBridgeError(f"RAGFlow parsing failed: {failed}", payload=failed)
                    if pending:
                        time.sleep(3)
                parsed_docs = [final_docs[doc_id] for doc_id in document_ids if doc_id in final_docs]

            self._update_job(job_id, message="Collecting chunks and preparing chat.", progress={"percent": 0.98})
            chunks = client.collect_dataset_chunks(dataset_id)
            chat = client.ensure_chat(dataset_id, name=body.get("chat_name") or f"{dataset_name}_rag_assistant")
            result = {
                "dataset": dataset,
                "dataset_id": dataset_id,
                "documents": parsed_docs or uploaded_docs,
                "document_ids": document_ids,
                "chat": chat,
                "chat_id": chat.get("id"),
                "chunk_count": len(chunks),
                "chunks": chunks,
                "parser_config": parser_config,
            }
            dump_json(state_path(), {k: v for k, v in result.items() if k != "chunks"})
            if body.get("output"):
                dump_json(body["output"], result)
            self._update_job(
                job_id,
                status="completed",
                message="Index completed.",
                progress={"percent": 1, "current_pages": sum(page for page in page_totals.values() if page) or None, "total_pages": sum(page for page in page_totals.values() if page) or None},
                result={
                    "dataset_id": result["dataset_id"],
                    "chat_id": result["chat_id"],
                    "documents": result["documents"],
                    "chunk_count": result["chunk_count"],
                    "chunks": result["chunks"],
                },
            )
        except Exception as exc:
            self._update_job(
                job_id,
                status="failed",
                message=str(exc),
                traceback=traceback.format_exc(),
            )

    def do_DELETE(self) -> None:
        path = urlparse(self.path).path
        try:
            body = self._read_json()
            if path == "/api/rag/documents":
                self._handle_delete_documents(body)
            else:
                self._send_json({"error": "not found"}, HTTPStatus.NOT_FOUND)
        except RAGFlowBridgeError as exc:
            self._send_json({"error": str(exc), "payload": exc.payload}, HTTPStatus.BAD_GATEWAY)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

    def _handle_delete_documents(self, body: dict[str, Any]) -> None:
        state = load_json(state_path())
        dataset_id = body.get("dataset_id") or state.get("dataset_id") or os.getenv("RAGFLOW_DATASET_ID")
        document_ids = body.get("document_ids") or body.get("ids")
        if not dataset_id:
            raise ValueError("No dataset configured.")
        if not isinstance(document_ids, list) or not all(isinstance(item, str) for item in document_ids):
            raise ValueError("`document_ids` must be a list of document ids.")

        client = RAGFlowClient(base_url=os.getenv("RAGFLOW_BASE_URL") or state.get("base_url"), api_key=body.get("api_key"))
        stop_result: dict[str, Any] | None = None
        docs_before = client.iter_documents(str(dataset_id))
        running_ids = {
            str(doc.get("id"))
            for doc in docs_before
            if str(doc.get("id")) in set(document_ids) and str(doc.get("run") or "").upper() == "RUNNING"
        }
        if running_ids:
            try:
                stop_result = client.stop_parsing_documents(str(dataset_id), sorted(running_ids))
            except RAGFlowBridgeError as exc:
                message = str(exc)
                error_code = ""
                if isinstance(exc.payload, dict):
                    error_code = str(((exc.payload.get("data") or {}).get("error_code")) or "")
                    message = str(exc.payload.get("message") or message)
                if "DOC_STOP_PARSING_INVALID_STATE" not in error_code and "already completed" not in message:
                    raise

        delete_result = client.delete_documents(str(dataset_id), document_ids)
        docs_after = client.iter_documents(str(dataset_id))
        state["document_ids"] = [doc.get("id") for doc in docs_after if doc.get("id")]
        state["chunk_count"] = sum(int(doc.get("chunk_count") or 0) for doc in docs_after)
        dump_json(state_path(), state)
        self._send_json(
            {
                "dataset_id": dataset_id,
                "deleted_document_ids": document_ids,
                "stop_result": stop_result,
                "delete_result": delete_result,
                "live": {
                    "document_count": len(docs_after),
                    "chunk_count": state["chunk_count"],
                    "documents": docs_after,
                },
            }
        )

    def _handle_index(self, body: dict[str, Any]) -> None:
        dataset_name = body.get("dataset_name") or "hackathon_textbooks"
        files = body.get("files")
        if not isinstance(files, list) or not all(isinstance(item, str) for item in files):
            raise ValueError("`files` must be a list of local file paths.")
        parser_config = body.get("parser_config")
        if isinstance(parser_config, str):
            parser_config = json.loads(parser_config)
        if parser_config is not None and not isinstance(parser_config, dict):
            raise ValueError("`parser_config` must be a JSON object.")
        result = index_files(
            dataset_name=dataset_name,
            files=files,
            base_url=body.get("base_url"),
            api_key=body.get("api_key"),
            embedding_model=body.get("embedding_model"),
            parser_config=parser_config,
            parse_timeout_seconds=int(body.get("parse_timeout_seconds") or 1800),
            reuse_dataset=bool(body.get("reuse_dataset", True)),
            chat_name=body.get("chat_name"),
            output=body.get("output"),
        )
        self._send_json(
            {
                "dataset_id": result["dataset_id"],
                "chat_id": result["chat_id"],
                "documents": result["documents"],
                "chunk_count": result["chunk_count"],
                "chunks": result["chunks"],
            }
        )

    def _handle_index_async(self, body: dict[str, Any]) -> None:
        files = body.get("files")
        if not isinstance(files, list) or not all(isinstance(item, str) for item in files):
            raise ValueError("`files` must be a list of local file paths.")
        job = self._start_index_job(files=files, body=body)
        self._send_json(job, HTTPStatus.ACCEPTED)

    def _handle_upload_index(self) -> None:
        files = self._read_multipart_files()
        result = index_files(
            dataset_name="hackathon_textbooks",
            files=files,
            parse_timeout_seconds=1800,
            reuse_dataset=True,
        )
        self._send_json(
            {
                "dataset_id": result["dataset_id"],
                "chat_id": result["chat_id"],
                "documents": result["documents"],
                "chunk_count": result["chunk_count"],
                "chunks": result["chunks"],
                "uploaded_files": files,
            }
        )

    def _handle_upload_index_async(self) -> None:
        files = self._read_multipart_files()
        job = self._start_index_job(
            files=files,
            body={"dataset_name": "hackathon_textbooks", "parse_timeout_seconds": 1800, "reuse_dataset": True},
        )
        job["uploaded_files"] = files
        self._send_json(job, HTTPStatus.ACCEPTED)

    def _handle_query(self, body: dict[str, Any]) -> None:
        question = str(body.get("question") or "").strip()
        if not question:
            raise ValueError("`question` is required.")

        state = load_json(state_path())
        dataset_id = body.get("dataset_id") or state.get("dataset_id") or os.getenv("RAGFLOW_DATASET_ID")
        chat_id = body.get("chat_id") or state.get("chat_id") or os.getenv("RAGFLOW_CHAT_ID")
        if not dataset_id and not chat_id:
            raise ValueError("No dataset/chat configured. Run /api/rag/index first or set RAGFLOW_DATASET_ID/RAGFLOW_CHAT_ID.")

        client = RAGFlowClient(
            base_url=body.get("base_url") or os.getenv("RAGFLOW_BASE_URL") or state.get("base_url"),
            api_key=body.get("api_key"),
        )
        if not chat_id:
            chat = client.ensure_chat(str(dataset_id), name=body.get("chat_name"))
            chat_id = chat["id"]
            state["dataset_id"] = dataset_id
            state["chat_id"] = chat_id
            dump_json(state_path(), state)
        elif dataset_id and body.get("refresh_chat", True):
            client.configure_chat(str(chat_id), str(dataset_id), name=body.get("chat_name"))

        raw = client.ask_chat(
            str(chat_id),
            question,
            session_id=body.get("session_id"),
            metadata_condition=body.get("metadata_condition"),
        )
        normalized = normalize_query_result(raw)
        normalized["session_id"] = raw.get("session_id")
        normalized["chat_id"] = chat_id
        normalized["dataset_id"] = dataset_id
        self._send_json(normalized)


def run(host: str | None = None, port: int | None = None) -> None:
    bind_host = host or os.getenv("RAG_BRIDGE_HOST") or "127.0.0.1"
    bind_port = port or int(os.getenv("RAG_BRIDGE_PORT") or 7861)
    server = ThreadingHTTPServer((bind_host, bind_port), RAGBridgeHandler)
    print(f"hackathon_rag_bridge listening on http://{bind_host}:{bind_port}")
    server.serve_forever()


if __name__ == "__main__":
    run()
