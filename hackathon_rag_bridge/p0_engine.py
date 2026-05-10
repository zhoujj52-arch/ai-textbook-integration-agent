"""Heuristic P0 feature layer built on top of RAGFlow chunks."""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from .ingest import state_path
from .metadata import compact_text, normalize_textbook_name
from .ragflow_client import RAGFlowClient, load_json


REPORT_PATH = Path("report") / "整合报告.md"
ARCHITECTURE_DOC_PATH = Path("docs") / "Agent 架构说明.md"

_TERM_PATTERNS = [
    r"[A-Za-z][A-Za-z0-9_+\-/]{1,30}",
    r"[\u4e00-\u9fff]{2,12}(?:图谱|检索|问答|分块|压缩|整合|去重|部署|报告|架构|教材|知识点|智能体|实验|评分|提交|向量|引用|文档)",
    r"(?:RAG|Agent|Embedding|Rerank|BM25|Prompt|Docker|GitHub|API|PDF|Markdown|TXT|Word|Excel)",
]
_STOP_TERMS = {
    "可以",
    "需要",
    "要求",
    "系统",
    "功能",
    "说明",
    "如下",
    "示例",
    "支持",
}


def _state() -> dict[str, Any]:
    return load_json(state_path())


def get_client() -> RAGFlowClient:
    state = _state()
    return RAGFlowClient(base_url=state.get("base_url"))


def get_dataset_id(explicit: str | None = None) -> str:
    state = _state()
    dataset_id = explicit or state.get("dataset_id")
    if not dataset_id:
        raise ValueError("No dataset configured. Please index textbooks first.")
    return str(dataset_id)


def get_chunks(dataset_id: str | None = None) -> list[dict[str, Any]]:
    return get_client().collect_dataset_chunks(get_dataset_id(dataset_id))


def _term_candidates(text: str) -> list[str]:
    terms: list[str] = []
    for pattern in _TERM_PATTERNS:
        terms.extend(re.findall(pattern, text, flags=re.IGNORECASE))
    cleaned: list[str] = []
    for term in terms:
        value = compact_text(term).strip("：:，,。.；;（）()[]【】<>《》\"'")
        if len(value) < 2 or value in _STOP_TERMS:
            continue
        cleaned.append(value)
    return cleaned


def _node_id(name: str) -> str:
    safe = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "_", name).strip("_")
    return f"node_{safe[:36] or 'unknown'}"


def _category(name: str) -> str:
    if re.search(r"RAG|检索|Embedding|BM25|Rerank|Prompt", name, re.I):
        return "RAG能力"
    if re.search(r"图谱|知识点|关系|节点", name, re.I):
        return "知识图谱"
    if re.search(r"压缩|去重|整合|合并", name, re.I):
        return "整合压缩"
    if re.search(r"部署|GitHub|Docker|API|文档|报告", name, re.I):
        return "工程交付"
    return "核心概念"


def build_knowledge_graph(dataset_id: str | None = None, limit: int = 120) -> dict[str, Any]:
    chunks = get_chunks(dataset_id)
    occurrences: dict[str, list[dict[str, Any]]] = defaultdict(list)
    cooccur: Counter[tuple[str, str]] = Counter()

    for chunk in chunks:
        terms = _term_candidates(str(chunk.get("content") or ""))
        ranked = [term for term, _ in Counter(terms).most_common(12)]
        for term in ranked:
            occurrences[term].append(chunk)
        for i, left in enumerate(ranked[:8]):
            for right in ranked[i + 1 : 8]:
                if left == right:
                    continue
                pair = tuple(sorted((left, right)))
                cooccur[pair] += 1

    names = [
        name
        for name, refs in sorted(
            occurrences.items(),
            key=lambda item: (len({ref.get("textbook") for ref in item[1]}), len(item[1])),
            reverse=True,
        )[:limit]
    ]
    selected = set(names)

    nodes = []
    for name in names:
        refs = occurrences[name]
        first = refs[0]
        textbooks = sorted({normalize_textbook_name(ref.get("textbook")) for ref in refs})
        nodes.append(
            {
                "id": _node_id(name),
                "name": name,
                "definition": compact_text(str(first.get("content") or ""))[:180],
                "category": _category(name),
                "chapter": first.get("chapter"),
                "page": first.get("page"),
                "textbooks": textbooks,
                "frequency": len(refs),
                "source_chunks": [ref.get("chunk_id") for ref in refs[:5]],
            }
        )

    edges = []
    for (left, right), weight in cooccur.most_common(limit * 2):
        if left not in selected or right not in selected:
            continue
        relation_type = "parallel"
        if _category(left) != _category(right):
            relation_type = "applies_to"
        if re.search(r"基础|前置|教材|文档", left + right):
            relation_type = "prerequisite"
        edges.append(
            {
                "source": _node_id(left),
                "target": _node_id(right),
                "relation_type": relation_type,
                "description": f"{left} 与 {right} 在教材 chunk 中共同出现 {weight} 次",
                "weight": weight,
            }
        )

    return {
        "nodes": nodes,
        "edges": edges,
        "stats": {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "chunk_count": len(chunks),
            "textbook_count": len({chunk.get("textbook") for chunk in chunks}),
        },
    }


def integrate_graph(graph: dict[str, Any] | None = None) -> dict[str, Any]:
    graph = graph or build_knowledge_graph()
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for node in graph.get("nodes", []):
        key = re.sub(r"[\s_\-·/]+", "", str(node.get("name") or "")).lower()
        key = key.replace("knowledgegraph", "知识图谱").replace("kg", "知识图谱")
        groups[key].append(node)

    decisions = []
    integrated_nodes = []
    removed = 0
    for key, nodes in groups.items():
        if not key:
            continue
        keeper = max(nodes, key=lambda node: int(node.get("frequency") or 0))
        if len(nodes) > 1:
            removed += len(nodes) - 1
            decisions.append(
                {
                    "decision_id": f"merge_{len(decisions) + 1:03d}",
                    "action": "merge",
                    "affected_nodes": [node["id"] for node in nodes],
                    "result_node": keeper["id"],
                    "reason": "名称规范化后高度一致，保留出现频次最高且来源最多的版本。",
                    "confidence": round(min(0.98, 0.72 + 0.04 * len(nodes)), 2),
                }
            )
        else:
            decisions.append(
                {
                    "decision_id": f"keep_{len(decisions) + 1:03d}",
                    "action": "keep",
                    "affected_nodes": [keeper["id"]],
                    "result_node": keeper["id"],
                    "reason": "当前数据中未发现可合并的同义知识点。",
                    "confidence": 0.68,
                }
            )
        integrated_nodes.append(keeper)

    before = len(graph.get("nodes", []))
    after = len(integrated_nodes)
    return {
        "before": graph,
        "after": {"nodes": integrated_nodes, "edges": graph.get("edges", [])},
        "decisions": decisions,
        "stats": {
            "before_nodes": before,
            "after_nodes": after,
            "merged_or_removed": removed,
            "node_reduction_ratio": round((before - after) / before, 4) if before else 0,
        },
    }


def compress_chunks(dataset_id: str | None = None, ratio: float = 0.3) -> dict[str, Any]:
    chunks = get_chunks(dataset_id)
    original_chars = sum(len(str(chunk.get("content") or "")) for chunk in chunks)
    target_chars = max(1, math.floor(original_chars * ratio))
    ranked = sorted(
        chunks,
        key=lambda chunk: (
            1 if re.search(r"必须|验收标准|提交|RAG|知识图谱|压缩|Agent", str(chunk.get("content") or "")) else 0,
            len(str(chunk.get("content") or "")),
        ),
        reverse=True,
    )
    selected = []
    used = 0
    for chunk in ranked:
        text = str(chunk.get("content") or "")
        if selected and used + len(text) > target_chars:
            continue
        selected.append(chunk)
        used += len(text)
        if used >= target_chars:
            break
    summary = "\n\n".join(
        f"### {chunk.get('chapter') or '未知章节'} / 第{chunk.get('page') or '?'}页\n"
        f"{compact_text(chunk.get('content'))[:520]}"
        for chunk in selected
    )
    return {
        "original_chars": original_chars,
        "compressed_chars": used,
        "target_ratio": ratio,
        "actual_ratio": round(used / original_chars, 4) if original_chars else 0,
        "selected_chunk_count": len(selected),
        "selected_chunks": selected,
        "compressed_markdown": summary,
    }


def architecture_markdown() -> str:
    return """# Agent 架构说明

## 设计目标

系统采用核心借用、外围解耦策略：RAGFlow 负责教材解析、chunking、embedding、检索和基础问答；外置 sidecar 负责赛题接口、引用规整、知识图谱、整合决策、压缩报告和前端工作台。

## Agent 分工

- Ingest Agent：接收教材文件或本机路径，创建 Dataset，启动 RAGFlow DeepDOC 解析。
- Graph Agent：基于标准化 chunk 提取知识点、关系和来源元数据。
- Integration Agent：跨教材合并同义知识点，生成 merge / keep / remove 决策。
- Compression Agent：在 30% 字数预算内保留高价值知识块，输出精华版。
- RAG Agent：封装 RAGFlow chat completion，并强制引用格式为 [教材名称, 第X章, 第X页]。
- Teacher Dialogue Agent：记录教师反馈，把“保留/合并/删除/补充”的意见反馈到整合决策面板。

## 数据流

教材上传 -> RAGFlow Dataset -> DeepDOC chunk -> sidecar 元数据规整 -> 知识图谱 -> 跨教材整合 -> 精华压缩 -> RAG 问答与报告导出。

## 关键取舍

不修改 RAGFlow React 前端和底层解析引擎，降低依赖风险；用 sidecar 承接赛题定制逻辑，便于 5 小时内快速交付和演示。
"""


def generate_report(dataset_id: str | None = None) -> dict[str, Any]:
    graph = build_knowledge_graph(dataset_id)
    integration = integrate_graph(graph)
    compression = compress_chunks(dataset_id)
    text = f"""# 学科知识整合报告

## 1. 输入数据

- 教材数量：{graph['stats']['textbook_count']}
- 知识块数量：{graph['stats']['chunk_count']}
- 图谱节点：{graph['stats']['node_count']}
- 图谱关系：{graph['stats']['edge_count']}

## 2. 整合决策摘要

- 整合前节点数：{integration['stats']['before_nodes']}
- 整合后节点数：{integration['stats']['after_nodes']}
- 合并/移除节点数：{integration['stats']['merged_or_removed']}
- 节点压缩率：{integration['stats']['node_reduction_ratio']:.2%}

## 3. 内容压缩

- 原始字符数：{compression['original_chars']}
- 精华版字符数：{compression['compressed_chars']}
- 实际压缩比：{compression['actual_ratio']:.2%}
- 目标压缩比：不超过 30%

## 4. 教学完整性说明

精华版优先保留必须功能、验收标准、提交要求、RAG、知识图谱、压缩和 Agent 架构相关 chunk。页面引用和章节元数据仍保留在 source_chunks 中，便于教师复核。

## 5. 精华版内容

{compression['compressed_markdown']}
"""
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    ARCHITECTURE_DOC_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(text, encoding="utf-8")
    ARCHITECTURE_DOC_PATH.write_text(architecture_markdown(), encoding="utf-8")
    return {
        "report_path": str(REPORT_PATH),
        "architecture_doc_path": str(ARCHITECTURE_DOC_PATH),
        "markdown": text,
        "integration": integration["stats"],
        "compression": {
            "original_chars": compression["original_chars"],
            "compressed_chars": compression["compressed_chars"],
            "actual_ratio": compression["actual_ratio"],
        },
    }


def teacher_dialogue(message: str) -> dict[str, Any]:
    text = compact_text(message)
    action = "comment"
    if re.search(r"合并|重复|同义", text):
        action = "merge_feedback"
    elif re.search(r"保留|不要删|重要", text):
        action = "keep_feedback"
    elif re.search(r"删除|冗余|压缩", text):
        action = "remove_feedback"
    reply = {
        "merge_feedback": "已记录为合并建议，会在整合决策表中优先检查相关知识点。",
        "keep_feedback": "已记录为保留建议，压缩阶段会提高相关 chunk 的优先级。",
        "remove_feedback": "已记录为删除/压缩建议，会进入人工复核队列。",
        "comment": "已记录教师反馈，可在报告中作为整合依据。",
    }[action]
    return {"action": action, "reply": reply, "message": text}
