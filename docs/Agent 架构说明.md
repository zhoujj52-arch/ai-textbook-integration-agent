# Agent 架构说明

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
