# 提交链接准备

## GitHub 仓库链接

仓库必须是 Public，并且不要提交教材 PDF、`.hackathon_uploads/`、`.hackathon_rag_bridge_state.json` 或 API Key。

建议提交前执行：

```powershell
cd "D:\浏览器下载\ragflow-main\ragflow-main"
git status
```

确认没有 PDF 或密钥文件后再：

```powershell
git add .gitignore docs report hackathon_rag_bridge
git commit -m "Add hackathon RAG bridge and P0 workspace"
git push origin main
```

如果还没有远端仓库：

```powershell
git remote add origin https://github.com/<your-user>/<your-repo>.git
git push -u origin main
```

## 部署链接

当前项目依赖本机 RAGFlow、模型配置和正在索引的 Dataset。为了让部署链接与当前项目状态同步，推荐用公网隧道暴露本机 sidecar：

```powershell
cd "D:\浏览器下载\ragflow-main\ragflow-main"

$env:RAGFLOW_BASE_URL="http://127.0.0.1:9380"
$env:RAGFLOW_API_KEY="<your-ragflow-api-key>"
& "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe" -m hackathon_rag_bridge.api
```

另开 PowerShell：

```powershell
powershell -ExecutionPolicy Bypass -File .\hackathon_rag_bridge\scripts\start_public_tunnel.ps1
```

把输出的 `https://*.trycloudflare.com` 填到“部署链接”。保持 RAGFlow、sidecar、tunnel 三个窗口运行，部署链接就会实时反映当前索引和问答状态。

## 提交前检查

```powershell
powershell -ExecutionPolicy Bypass -File .\hackathon_rag_bridge\scripts\pre_submit_check.ps1
```
