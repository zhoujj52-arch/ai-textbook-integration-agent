param(
    [string]$BridgeUrl = "http://127.0.0.1:7861"
)

$ErrorActionPreference = "Stop"

Write-Host "Checking sidecar:" $BridgeUrl
$status = Invoke-RestMethod -Uri "$BridgeUrl/api/rag/status" -TimeoutSec 20
Write-Host "Dataset:" $status.dataset_id
Write-Host "Documents:" $status.live.document_count
Write-Host "Chunks:" $status.live.chunk_count

Write-Host ""
Write-Host "Checking RAG citation format..."
$body = @{ question = "这份赛题的提交要求是什么？" } | ConvertTo-Json
$query = Invoke-RestMethod -Method POST -Uri "$BridgeUrl/api/rag/query" -ContentType "application/json; charset=utf-8" -Body $body -TimeoutSec 180
Write-Host "Has required citations:" $query.citation_validation.has_required_citations
Write-Host "Remaining RAGFlow IDs:" (($query.citation_validation.ragflow_id_markers_remaining | ForEach-Object { $_ }) -join ",")

Write-Host ""
Write-Host "Generating report..."
$report = Invoke-RestMethod -Method POST -Uri "$BridgeUrl/api/report" -TimeoutSec 60
Write-Host "Report:" $report.report_path
Write-Host "Architecture:" $report.architecture_doc_path

Write-Host ""
Write-Host "OK. Keep this sidecar running before opening the public deployment link."
