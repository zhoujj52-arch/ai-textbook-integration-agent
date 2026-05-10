"""Metadata normalization helpers for RAGFlow chunk and answer payloads."""

from __future__ import annotations

import re
from pathlib import PurePath
from typing import Any


UNKNOWN_CHAPTER = "\u672a\u77e5\u7ae0\u8282"
UNKNOWN_TEXTBOOK = "\u672a\u77e5\u6559\u6750"
NOT_FOUND_ANSWER = "\u5f53\u524d\u77e5\u8bc6\u5e93\u4e2d\u672a\u627e\u5230\u76f8\u5173\u4fe1\u606f"

_CN_NUM = "0-9\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341\u767e\u5343\u4e07\u96f6\u4e24\u3007"
_CHAPTER_RE = re.compile(
    rf"(?P<title>(\u7b2c\s*[{_CN_NUM}]+\s*[\u7ae0\u8282\u7bc7\u7f16\u5355\u5143]\s*"
    rf"[^\n\r\u3002\uff1b;:\uff1a]{{0,80}}|Chapter\s+[0-9IVXLCDM]+[^\n\r]{{0,80}}))",
    re.IGNORECASE,
)
_SECTION_RE = re.compile(
    rf"(?P<title>(\u7b2c\s*[{_CN_NUM}]+\s*\u8282\s*"
    rf"[^\n\r\u3002\uff1b;:\uff1a]{{0,80}}|[{_CN_NUM}]+[.\u3001]\s*[^\n\r]{{1,80}}))"
)
_NUMERIC_HEADING_RE = re.compile(r"^(?P<num>[1-9]\d*)(?:\.\d+)*\.?\s+(?P<title>[A-Za-z\u4e00-\u9fff][^\n\r]{0,70})$")
_REQUIRED_CITATION_RE = re.compile(r"\[[^\[\],]+,\s*\u7b2c[^,\]]+\u7ae0,\s*\u7b2c\d+\u9875\]")
_RAGFLOW_ID_RE = re.compile(r"\[ID:(?P<idx>\d+)\]")
_RAGFLOW_PARTIAL_ID_RE = re.compile(r"\[ID:(?P<idx>\d+)\]?$")
_PAGE_FOOTER_RE = re.compile(r"\u7b2c\s*\d+\s*\u9875\s*/\s*\u5171\s*\d+\s*\u9875")


def compact_text(value: Any) -> str:
    """Collapse whitespace without changing user-visible words."""
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def normalize_textbook_name(value: Any) -> str:
    """Return a display-ready textbook name from a RAGFlow document field."""
    name = compact_text(value)
    if not name:
        return UNKNOWN_TEXTBOOK
    return PurePath(name).name


def page_from_positions(positions: Any) -> int | None:
    """Extract the 1-based page number stored by RAGFlow in positions."""
    if not isinstance(positions, list):
        return None
    for pos in positions:
        if isinstance(pos, (list, tuple)) and pos:
            try:
                page = int(pos[0])
            except (TypeError, ValueError):
                continue
            if page > 0:
                return page
    return None


def _chapter_from_numeric_heading(line: str) -> str | None:
    """Convert numbered headings into a chapter-like label for citations."""
    text = compact_text(line).lstrip()
    if not text or text[0] in {"\u2022", "-", "\u2013", "\u2014", "*", "\u00b7"}:
        return None
    if len(text) > 90 or "\u9875/\u5171" in text:
        return None
    match = _NUMERIC_HEADING_RE.match(text)
    if not match:
        return None
    title = compact_text(match.group("title"))
    if not title:
        return None
    return f"\u7b2c{match.group('num')}\u7ae0 {title}"


def _page_from_chunk(chunk: dict[str, Any]) -> int | None:
    page = page_from_positions(chunk.get("positions") or chunk.get("position_int"))
    if page:
        return page
    page_values = chunk.get("page_num_int")
    if isinstance(page_values, list) and page_values:
        try:
            page = int(page_values[0])
            return page if page > 0 else None
        except (TypeError, ValueError):
            return None
    if page_values is not None:
        try:
            page = int(page_values)
            return page if page > 0 else None
        except (TypeError, ValueError):
            return None
    return None


def infer_chapter(content: str, fallback: str | None = None) -> str:
    """Infer the current chapter or section title from chunk text."""
    text = content or ""
    has_real_fallback = bool(fallback and fallback != UNKNOWN_CHAPTER)
    candidates: list[str] = []
    candidates_after_page_footer: list[str] = []
    section_candidate: str | None = None
    seen_page_footer = False
    for line in text.splitlines()[:40]:
        line = compact_text(line)
        if not line:
            continue
        if _PAGE_FOOTER_RE.search(line):
            seen_page_footer = True
            continue
        chapter = _CHAPTER_RE.search(line)
        if chapter:
            candidate = compact_text(chapter.group("title"))
            candidates.append(candidate)
            if seen_page_footer:
                candidates_after_page_footer.append(candidate)
            continue
        numeric_chapter = _chapter_from_numeric_heading(line)
        if numeric_chapter:
            candidates.append(numeric_chapter)
            if seen_page_footer:
                candidates_after_page_footer.append(numeric_chapter)
            continue
        section = _SECTION_RE.search(line)
        if section and not has_real_fallback and section_candidate is None:
            section_candidate = compact_text(section.group("title"))
    if candidates_after_page_footer:
        return candidates_after_page_footer[0]
    if candidates:
        return candidates[0]
    if section_candidate:
        return section_candidate
    return fallback or UNKNOWN_CHAPTER


def _chunk_id(chunk: dict[str, Any]) -> str:
    return str(chunk.get("id") or chunk.get("chunk_id") or "")


def _chunk_content(chunk: dict[str, Any]) -> str:
    return str(chunk.get("content") or chunk.get("content_with_weight") or "")


def _chunk_textbook(chunk: dict[str, Any], document: dict[str, Any] | None = None) -> str:
    document = document or {}
    return normalize_textbook_name(
        chunk.get("docnm_kwd")
        or chunk.get("document_name")
        or chunk.get("document_keyword")
        or document.get("name")
        or document.get("docnm_kwd")
    )


def normalize_chunk(
    chunk: dict[str, Any],
    document: dict[str, Any] | None = None,
    fallback_chapter: str | None = None,
) -> tuple[dict[str, Any], str]:
    """Normalize a RAGFlow chunk into the hackathon citation schema."""
    content = _chunk_content(chunk)
    chapter = infer_chapter(content, fallback_chapter)
    positions = chunk.get("positions") or chunk.get("position_int") or []
    page = _page_from_chunk(chunk)
    normalized = {
        "chunk_id": _chunk_id(chunk),
        "textbook": _chunk_textbook(chunk, document),
        "document_id": str(chunk.get("document_id") or chunk.get("doc_id") or (document or {}).get("id") or ""),
        "chapter": chapter,
        "page": page,
        "content": content,
        "positions": positions,
    }
    for key in ("similarity", "vector_similarity", "term_similarity"):
        if key in chunk and chunk[key] is not None:
            normalized[key] = chunk[key]
    return normalized, chapter


def normalize_chunks_for_document(
    chunks: list[dict[str, Any]],
    document: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Normalize all chunks for one document while carrying chapter context."""
    normalized: list[dict[str, Any]] = []
    current_chapter: str | None = None
    for chunk in chunks:
        item, current_chapter = normalize_chunk(chunk, document, current_chapter)
        normalized.append(item)
    return normalized


def chunks_from_reference(reference: Any) -> list[dict[str, Any]]:
    """Extract chunks from RAGFlow reference payloads in list or map form."""
    if not reference:
        return []
    if isinstance(reference, list):
        return [chunk for chunk in reference if isinstance(chunk, dict)]
    if isinstance(reference, dict):
        chunks = reference.get("chunks", reference)
        if isinstance(chunks, dict):
            return [chunk for chunk in chunks.values() if isinstance(chunk, dict)]
        if isinstance(chunks, list):
            return [chunk for chunk in chunks if isinstance(chunk, dict)]
    return []


def chapter_label_for_citation(chapter: Any) -> str:
    """Reduce a chapter title like 'Chapter 4' or 'di-si-zhang title' to its strict label."""
    chapter_text = compact_text(chapter)
    match = re.search(rf"\u7b2c\s*([{_CN_NUM}]+)\s*\u7ae0", chapter_text)
    if match:
        return f"\u7b2c{match.group(1)}\u7ae0"
    match = re.search(r"Chapter\s+([0-9IVXLCDM]+)", chapter_text, flags=re.IGNORECASE)
    if match:
        return f"\u7b2c{match.group(1)}\u7ae0"
    match = re.match(r"([1-9]\d*)(?:\.\d+)*\.?\s+", chapter_text)
    if match:
        return f"\u7b2c{match.group(1)}\u7ae0"
    return "\u7b2c\u672a\u77e5\u7ae0"


def format_citation(citation: dict[str, Any]) -> str:
    """Format one citation as required by the hackathon statement."""
    textbook = citation.get("textbook") or UNKNOWN_TEXTBOOK
    chapter_text = chapter_label_for_citation(citation.get("chapter") or UNKNOWN_CHAPTER)
    page = citation.get("page") or 0
    return f"[{textbook}, {chapter_text}, \u7b2c{page}\u9875]"


def answer_has_required_citation(answer: str) -> bool:
    return bool(_REQUIRED_CITATION_RE.search(answer or ""))


def citation_from_chunk(chunk: dict[str, Any], fallback_chapter: str | None = None) -> dict[str, Any]:
    normalized, _ = normalize_chunk(chunk, fallback_chapter=fallback_chapter)
    return citation_from_normalized_chunk(normalized, chunk)


def citation_from_normalized_chunk(
    normalized: dict[str, Any],
    raw_chunk: dict[str, Any] | None = None,
) -> dict[str, Any]:
    raw_chunk = raw_chunk or {}
    score = (
        normalized.get("similarity")
        or raw_chunk.get("similarity")
        or raw_chunk.get("relevance_score")
        or normalized.get("vector_similarity")
        or raw_chunk.get("vector_similarity")
        or normalized.get("term_similarity")
        or raw_chunk.get("term_similarity")
    )
    return {
        "textbook": normalized["textbook"],
        "chapter": normalized["chapter"],
        "page": normalized["page"],
        "relevance_score": score,
        "chunk_id": normalized["chunk_id"],
        "citation": format_citation(normalized),
    }


def _dedupe_citations(citations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[tuple[Any, Any, Any, Any]] = set()
    out: list[dict[str, Any]] = []
    for citation in citations:
        key = (
            citation.get("textbook"),
            citation.get("chapter"),
            citation.get("page"),
            citation.get("chunk_id"),
        )
        if key in seen:
            continue
        seen.add(key)
        out.append(citation)
    return out


def replace_ragflow_id_citations(answer: str, citations: list[dict[str, Any]]) -> str:
    """Replace RAGFlow's [ID:n] markers with the required textbook citations."""
    if not answer or not citations:
        return answer

    def replacement(match: re.Match[str]) -> str:
        idx = int(match.group("idx"))
        if idx >= len(citations):
            return match.group(0)
        return format_citation(citations[idx])

    answer = _RAGFLOW_ID_RE.sub(replacement, answer)
    return _RAGFLOW_PARTIAL_ID_RE.sub(replacement, answer)


def normalize_query_result(raw_data: dict[str, Any]) -> dict[str, Any]:
    """Return the API response shape required by the sidecar query endpoint."""
    answer = str(raw_data.get("answer") or raw_data.get("content") or "")
    reference = raw_data.get("reference") or {}
    ref_chunks = chunks_from_reference(reference)

    source_chunks = []
    citations_for_ids = []
    current_chapter: str | None = None
    for chunk in ref_chunks:
        normalized, current_chapter = normalize_chunk(chunk, fallback_chapter=current_chapter)
        source_chunks.append(normalized)
        citations_for_ids.append(citation_from_normalized_chunk(normalized, chunk))

    citations = _dedupe_citations(citations_for_ids)
    answer = replace_ragflow_id_citations(answer, citations_for_ids)
    if answer.strip() != NOT_FOUND_ANSWER and citations and not answer_has_required_citation(answer):
        citation_text = " ".join(format_citation(citation) for citation in citations[:3])
        answer = f"{answer.rstrip()}\n\n\u53c2\u8003\u6765\u6e90\uff1a{citation_text}"
    has_required_citations = answer_has_required_citation(answer)

    return {
        "answer": answer,
        "citations": citations,
        "source_chunks": source_chunks,
        "raw_reference": reference,
        "citation_validation": {
            "has_required_citations": has_required_citations,
            "ragflow_id_markers_remaining": _RAGFLOW_ID_RE.findall(answer) + _RAGFLOW_PARTIAL_ID_RE.findall(answer),
        },
    }
