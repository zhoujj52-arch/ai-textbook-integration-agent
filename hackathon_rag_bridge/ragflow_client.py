"""Small HTTP client for using RAGFlow as an external RAG core."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, BinaryIO

import requests


DEFAULT_BASE_URL = "http://127.0.0.1:9380"
DEFAULT_CHUNK_METHOD = "naive"
DEFAULT_PARSER_CONFIG = {
    "layout_recognize": "DeepDOC",
    "chunk_token_num": 650,
    "delimiter": "\n!?;\u3002\uff1b\uff01\uff1f",
}
NOT_FOUND_ANSWER = "\u5f53\u524d\u77e5\u8bc6\u5e93\u4e2d\u672a\u627e\u5230\u76f8\u5173\u4fe1\u606f"
HACKATHON_PROMPT = (
    "\u4f60\u662f\u5b66\u79d1\u6559\u6750 RAG \u7cbe\u51c6\u95ee\u7b54\u52a9\u624b\u3002\n\n"
    "\u53ea\u5141\u8bb8\u57fa\u4e8e\u4e0b\u9762\u77e5\u8bc6\u5e93\u4e0a\u4e0b\u6587\u56de\u7b54\uff0c"
    "\u4e0d\u5f97\u4f7f\u7528\u81ea\u8eab\u77e5\u8bc6\u8865\u5145\u3001\u731c\u6d4b\u6216\u7f16\u9020\u3002\n\n"
    "\u77e5\u8bc6\u5e93\u4e0a\u4e0b\u6587\uff1a\n{knowledge}\n\n"
    "\u56de\u7b54\u89c4\u5219\uff1a\n"
    "1. \u6bcf\u4e2a\u5173\u952e\u7ed3\u8bba\u5fc5\u987b\u5e26\u539f\u6587\u5f15\u7528\u3002\n"
    "2. \u5f15\u7528\u683c\u5f0f\u5fc5\u987b\u4e25\u683c\u4e3a "
    "[\u6559\u6750\u540d\u79f0, \u7b2cX\u7ae0, \u7b2cX\u9875]\u3002\n"
    "3. \u5982\u679c\u4e0a\u4e0b\u6587\u4e2d\u627e\u4e0d\u5230\u7b54\u6848\uff0c"
    f"\u53ea\u56de\u590d\uff1a{NOT_FOUND_ANSWER}\n"
    "4. \u56de\u7b54\u5e94\u7b80\u6d01\u3001\u76f4\u63a5\uff0c\u4f18\u5148\u4f7f\u7528\u4e2d\u6587\u3002\n"
)


class RAGFlowBridgeError(RuntimeError):
    """Raised when RAGFlow returns an HTTP or application-level error."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        payload: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


class RAGFlowClient:
    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        *,
        timeout: int = 60,
    ) -> None:
        self.base_url = self._normalize_base_url(base_url or os.getenv("RAGFLOW_BASE_URL") or DEFAULT_BASE_URL)
        self.api_key = api_key or os.getenv("RAGFLOW_API_KEY") or ""
        if not self.api_key:
            raise RAGFlowBridgeError("RAGFLOW_API_KEY is required.")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {self.api_key}"})

    @staticmethod
    def _normalize_base_url(base_url: str) -> str:
        base = base_url.rstrip("/")
        if base.endswith("/api/v1"):
            base = base[: -len("/api/v1")]
        return base

    @property
    def api_url(self) -> str:
        return f"{self.base_url}/api/v1"

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        files: list[tuple[str, tuple[str, BinaryIO]]] | None = None,
        stream: bool = False,
        timeout: int | None = None,
    ) -> requests.Response:
        url = f"{self.api_url}{path}"
        response = self.session.request(
            method,
            url,
            params=params,
            json=json_body,
            files=files,
            stream=stream,
            timeout=timeout or self.timeout,
        )
        if response.status_code >= 400:
            raise RAGFlowBridgeError(
                f"RAGFlow HTTP {response.status_code}: {response.text[:500]}",
                status_code=response.status_code,
            )
        return response

    def _json(self, response: requests.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError as exc:
            raise RAGFlowBridgeError(f"RAGFlow returned non-JSON response: {response.text[:500]}") from exc
        if payload.get("code") not in (0, None):
            raise RAGFlowBridgeError(payload.get("message") or "RAGFlow application error", payload=payload)
        return payload

    def get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._json(self._request("GET", path, params=params))

    def post(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._json(self._request("POST", path, json_body=body or {}))

    def put(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        return self._json(self._request("PUT", path, json_body=body))

    def delete(self, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        return self._json(self._request("DELETE", path, json_body=body or {}))

    def list_datasets(self, *, name: str | None = None, dataset_id: str | None = None) -> list[dict[str, Any]]:
        page = 1
        page_size = 100
        datasets: list[dict[str, Any]] = []
        while True:
            params: dict[str, Any] = {
                "page": page,
                "page_size": page_size,
                "orderby": "create_time",
                "desc": True,
            }
            if dataset_id:
                params["id"] = dataset_id
            try:
                payload = self.get("/datasets", params)
            except RAGFlowBridgeError:
                if dataset_id:
                    return []
                raise
            batch = payload.get("data") or []
            if not isinstance(batch, list):
                return []
            datasets.extend(batch)
            total = int(payload.get("total") or len(datasets))
            if len(datasets) >= total or len(batch) < page_size:
                break
            page += 1
        if name:
            datasets = [dataset for dataset in datasets if dataset.get("name") == name]
        if dataset_id:
            datasets = [dataset for dataset in datasets if dataset.get("id") == dataset_id]
        return datasets

    def create_dataset(
        self,
        name: str,
        *,
        chunk_method: str = DEFAULT_CHUNK_METHOD,
        parser_config: dict[str, Any] | None = None,
        embedding_model: str | None = None,
        description: str | None = None,
    ) -> dict[str, Any]:
        body = {
            "name": name,
            "chunk_method": chunk_method,
            "parser_config": parser_config or DEFAULT_PARSER_CONFIG,
            "permission": "me",
        }
        if embedding_model:
            body["embedding_model"] = embedding_model
        if description:
            body["description"] = description
        return self.post("/datasets", body)["data"]

    def ensure_dataset(
        self,
        name: str,
        *,
        reuse: bool = True,
        chunk_method: str = DEFAULT_CHUNK_METHOD,
        parser_config: dict[str, Any] | None = None,
        embedding_model: str | None = None,
    ) -> dict[str, Any]:
        if reuse:
            matches = self.list_datasets(name=name)
            if matches:
                return matches[0]
        return self.create_dataset(
            name,
            chunk_method=chunk_method,
            parser_config=parser_config,
            embedding_model=embedding_model,
            description="Hackathon textbook RAG dataset managed by hackathon_rag_bridge.",
        )

    def upload_documents(self, dataset_id: str, file_paths: list[str | Path]) -> list[dict[str, Any]]:
        handles: list[BinaryIO] = []
        files: list[tuple[str, tuple[str, BinaryIO]]] = []
        try:
            for file_path in file_paths:
                path = Path(file_path)
                if not path.is_file():
                    raise RAGFlowBridgeError(f"Document file not found: {path}")
                handle = path.open("rb")
                handles.append(handle)
                files.append(("file", (path.name, handle)))
            response = self._request("POST", f"/datasets/{dataset_id}/documents", files=files, timeout=300)
            return self._json(response).get("data") or []
        finally:
            for handle in handles:
                handle.close()

    def list_documents(
        self,
        dataset_id: str,
        *,
        document_id: str | None = None,
        page: int = 1,
        page_size: int = 100,
    ) -> tuple[list[dict[str, Any]], int]:
        payload = self.get(
            f"/datasets/{dataset_id}/documents",
            {
                "id": document_id,
                "page": page,
                "page_size": page_size,
                "orderby": "create_time",
                "desc": True,
            },
        )
        data = payload.get("data") or {}
        return data.get("docs") or [], int(data.get("total") or 0)

    def iter_documents(self, dataset_id: str, *, page_size: int = 100) -> list[dict[str, Any]]:
        page = 1
        docs: list[dict[str, Any]] = []
        while True:
            batch, total = self.list_documents(dataset_id, page=page, page_size=page_size)
            docs.extend(batch)
            if len(docs) >= total or not batch:
                return docs
            page += 1

    def parse_documents(self, dataset_id: str, document_ids: list[str]) -> None:
        if not document_ids:
            raise RAGFlowBridgeError("document_ids is required.")
        self.post(f"/datasets/{dataset_id}/chunks", {"document_ids": document_ids})

    def stop_parsing_documents(self, dataset_id: str, document_ids: list[str]) -> dict[str, Any]:
        if not document_ids:
            raise RAGFlowBridgeError("document_ids is required.")
        return self.delete(f"/datasets/{dataset_id}/chunks", {"document_ids": document_ids})

    def delete_documents(self, dataset_id: str, document_ids: list[str]) -> dict[str, Any]:
        if not document_ids:
            raise RAGFlowBridgeError("document_ids is required.")
        return self.delete(f"/datasets/{dataset_id}/documents", {"ids": document_ids})

    def wait_for_documents(
        self,
        dataset_id: str,
        document_ids: list[str],
        *,
        timeout_seconds: int = 1800,
        interval_seconds: float = 2.0,
    ) -> list[dict[str, Any]]:
        deadline = time.time() + timeout_seconds
        pending = set(document_ids)
        final_docs: dict[str, dict[str, Any]] = {}
        terminal = {"DONE", "FAIL", "CANCEL"}
        while pending:
            if time.time() > deadline:
                raise RAGFlowBridgeError(f"Timed out waiting for parsing: {sorted(pending)}")
            for document_id in list(pending):
                docs, _ = self.list_documents(dataset_id, document_id=document_id)
                if not docs:
                    continue
                doc = docs[0]
                run = str(doc.get("run") or "").upper()
                if run in terminal:
                    final_docs[document_id] = doc
                    pending.remove(document_id)
            if pending:
                time.sleep(interval_seconds)
        failed = [doc for doc in final_docs.values() if str(doc.get("run")).upper() != "DONE"]
        if failed:
            raise RAGFlowBridgeError(f"RAGFlow parsing failed: {failed}", payload=failed)
        return [final_docs[doc_id] for doc_id in document_ids if doc_id in final_docs]

    def list_chunks(
        self,
        dataset_id: str,
        document_id: str,
        *,
        page_size: int = 100,
    ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        page = 1
        chunks: list[dict[str, Any]] = []
        doc_payload: dict[str, Any] = {}
        while True:
            payload = self.get(
                f"/datasets/{dataset_id}/documents/{document_id}/chunks",
                {"page": page, "page_size": page_size},
            )
            data = payload.get("data") or {}
            doc_payload = data.get("doc") or doc_payload
            batch = data.get("chunks") or []
            chunks.extend(batch)
            total = int(data.get("total") or 0)
            if len(chunks) >= total or not batch:
                return chunks, doc_payload
            page += 1

    def collect_dataset_chunks(self, dataset_id: str) -> list[dict[str, Any]]:
        from .metadata import normalize_chunks_for_document

        all_chunks: list[dict[str, Any]] = []
        for document in self.iter_documents(dataset_id):
            document_id = document.get("id")
            if not document_id:
                continue
            chunks, doc_payload = self.list_chunks(dataset_id, document_id)
            doc_info = {**document, **doc_payload}
            all_chunks.extend(normalize_chunks_for_document(chunks, doc_info))
        return all_chunks

    def list_chats(self, *, name: str | None = None, chat_id: str | None = None) -> list[dict[str, Any]]:
        page = 1
        page_size = 100
        chats: list[dict[str, Any]] = []
        while True:
            payload = self.get(
                "/chats",
                {
                    "page": page,
                    "page_size": page_size,
                    "orderby": "create_time",
                    "desc": True,
                },
            )
            batch = payload.get("data") or []
            if not isinstance(batch, list):
                return []
            chats.extend(batch)
            if len(batch) < page_size:
                break
            page += 1
        if name:
            chats = [chat for chat in chats if chat.get("name") == name]
        if chat_id:
            chats = [chat for chat in chats if chat.get("id") == chat_id]
        return chats

    def _chat_payload(self, name: str, dataset_ids: list[str], prompt: str = HACKATHON_PROMPT) -> dict[str, Any]:
        return {
            "name": name,
            "dataset_ids": dataset_ids,
            "llm": {
                "temperature": 0.1,
                "top_p": 0.3,
                "presence_penalty": 0.1,
                "frequency_penalty": 0.1,
                "max_tokens": 2048,
            },
            "prompt": {
                "prompt": prompt,
                "variables": [{"key": "knowledge", "optional": False}],
                "empty_response": NOT_FOUND_ANSWER,
                "opener": "\u8bf7\u63d0\u51fa\u6559\u6750\u76f8\u5173\u95ee\u9898\u3002",
                "show_quote": True,
                "top_n": 5,
                "top_k": 1024,
                "similarity_threshold": 0.2,
                "keywords_similarity_weight": 0.7,
            },
        }

    def configure_chat(
        self,
        chat_id: str,
        dataset_id: str,
        *,
        name: str | None = None,
        prompt: str = HACKATHON_PROMPT,
    ) -> None:
        chat_name = name or f"hackathon_rag_{dataset_id[:8]}"
        payload = self._chat_payload(chat_name, [dataset_id], prompt)
        self.put(
            f"/chats/{chat_id}",
            {"dataset_ids": [dataset_id], "prompt": payload["prompt"], "llm": payload["llm"]},
        )

    def ensure_chat(
        self,
        dataset_id: str,
        *,
        name: str | None = None,
        prompt: str = HACKATHON_PROMPT,
    ) -> dict[str, Any]:
        chat_name = name or f"hackathon_rag_{dataset_id[:8]}"
        matches = self.list_chats(name=chat_name)
        payload = self._chat_payload(chat_name, [dataset_id], prompt)
        if matches:
            chat = matches[0]
            self.put(
                f"/chats/{chat['id']}",
                {"dataset_ids": [dataset_id], "prompt": payload["prompt"], "llm": payload["llm"]},
            )
            refreshed = self.list_chats(chat_id=chat["id"])
            return refreshed[0] if refreshed else chat
        return self.post("/chats", payload)["data"]

    def create_session(self, chat_id: str, *, name: str = "Hackathon RAG Session") -> dict[str, Any]:
        return self.post(f"/chats/{chat_id}/sessions", {"name": name})["data"]

    def ask_chat(
        self,
        chat_id: str,
        question: str,
        *,
        session_id: str | None = None,
        metadata_condition: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not question.strip():
            raise RAGFlowBridgeError("question is required.")
        if not session_id:
            session = self.create_session(chat_id)
            session_id = session.get("id")
        if not session_id:
            raise RAGFlowBridgeError("RAGFlow did not return a session_id for chat completion.")
        body: dict[str, Any] = {"question": question, "stream": False, "session_id": session_id}
        if metadata_condition:
            body["metadata_condition"] = metadata_condition
        data = self.post(f"/chats/{chat_id}/completions", body).get("data") or {}
        if session_id and "session_id" not in data:
            data["session_id"] = session_id
        return data

    def sessions_ask_diagnostic(self, dataset_id: str, question: str) -> requests.Response:
        """Raw streaming fallback for /sessions/ask; callers parse SSE themselves."""
        return self._request(
            "POST",
            "/sessions/ask",
            json_body={"dataset_ids": [dataset_id], "question": question},
            stream=True,
        )


def dump_json(path: str | Path, payload: dict[str, Any]) -> None:
    Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_json(path: str | Path) -> dict[str, Any]:
    target = Path(path)
    if not target.exists():
        return {}
    return json.loads(target.read_text(encoding="utf-8-sig"))
