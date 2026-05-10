# Hackathon RAG Bridge

独立 sidecar 层，用于在不修改 RAGFlow React 前端和解析引擎的前提下完成赛题 P0 功能。

## 启动

```powershell
cd "D:\浏览器下载\ragflow-main\ragflow-main"

$env:RAGFLOW_BASE_URL="http://127.0.0.1:9380"
$env:RAGFLOW_API_KEY="<your-ragflow-api-key>"

& "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe" -m hackathon_rag_bridge.api
```

打开：

```text
http://127.0.0.1:7861/
```

## API

- `GET /api/rag/status`：索引状态。
- `POST /api/rag/index`：按本机路径创建 Dataset、上传教材、解析并导出 chunk。
- `POST /api/rag/upload-index`：浏览器文件上传并索引。
- `POST /api/rag/index-async`：按本机路径启动后台索引任务，返回 `job_id`。
- `POST /api/rag/upload-index-async`：浏览器批量上传并启动后台索引任务，返回 `job_id`。
- `GET /api/jobs/{job_id}`：查询后台索引任务状态。
- `DELETE /api/rag/documents`：删除已索引文档；若文档正在解析，会先尝试停止解析。
- `POST /api/rag/query`：RAG 问答，返回 `answer`、`citations`、`source_chunks`、`raw_reference`。
- `GET /api/graph`：知识图谱节点和边。
- `GET /api/integration`：跨教材整合决策。
- `GET /api/compression`：30% 精华压缩结果。
- `POST /api/integration/teacher`：教师反馈。
- `GET|POST /api/report`：生成整合报告和 Agent 架构说明。

## 前端覆盖的 P0

- 多格式教材加载与解析。
- 单本教材知识图谱构建与可视化。
- 知识图谱点击、缩放、拖拽、来源和频次展示。
- 跨教材整合决策与压缩比统计。
- RAG 精准问答与结构化引用。
- Agent 架构说明和整合报告。
- 教师多轮反馈。
- 开发文档和可复现启动步骤。
