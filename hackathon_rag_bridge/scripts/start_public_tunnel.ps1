param(
    [string]$BridgeUrl = "http://127.0.0.1:7861"
)

$ErrorActionPreference = "Stop"

if (-not (Get-Command cloudflared -ErrorAction SilentlyContinue)) {
    Write-Host "cloudflared not found."
    Write-Host "Install it with:"
    Write-Host "  winget install --id Cloudflare.cloudflared -e"
    throw "cloudflared is required to create a public deployment URL."
}

Write-Host "Starting public tunnel for:" $BridgeUrl
Write-Host "Copy the https://*.trycloudflare.com URL shown below into the deployment-link field."
Write-Host "Keep this window open until judging is done."
cloudflared tunnel --url $BridgeUrl
