$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $RepoRoot

$env:SVR_WEB_HTTP_PORT = "8080"
$env:SVR_WEB_HTTPS_PORT = "8443"
$env:SVR_HTTP_PORT = "9388"
$env:ADMIN_SVR_HTTP_PORT = "9389"
$env:SVR_MCP_PORT = "9390"

Write-Host "Starting RAGFlow CPU stack on alternate host ports:"
Write-Host "  Web UI: http://127.0.0.1:8080/"
Write-Host "  API:    http://127.0.0.1:9388/"
Write-Host "  Admin:  http://127.0.0.1:9389/"

docker compose -f docker\docker-compose.yml --profile cpu up -d --force-recreate ragflow-cpu
docker ps --format "table {{.Names}}`t{{.Status}}`t{{.Ports}}"
