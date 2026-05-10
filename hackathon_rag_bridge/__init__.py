"""Sidecar bridge for the hackathon RAGFlow integration."""

from .metadata import (
    answer_has_required_citation,
    format_citation,
    normalize_chunks_for_document,
    normalize_query_result,
)
from .ragflow_client import RAGFlowBridgeError, RAGFlowClient

__all__ = [
    "RAGFlowBridgeError",
    "RAGFlowClient",
    "answer_has_required_citation",
    "format_citation",
    "normalize_chunks_for_document",
    "normalize_query_result",
]
