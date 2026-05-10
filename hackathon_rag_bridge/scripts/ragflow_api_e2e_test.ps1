param(
    [string]$BaseUrl = $(if ($env:RAGFLOW_BASE_URL) { $env:RAGFLOW_BASE_URL } else { "http://127.0.0.1:9380" }),
    [string]$ApiKey = $env:RAGFLOW_API_KEY,
    [string]$FilePath = "",
    [string]$DatasetName = ("hackathon_e2e_" + (Get-Date -Format "yyyyMMdd_HHmmss")),
    [string]$Question = "",
    [int]$TimeoutSeconds = 1800,
    [string]$OutputPath = ".\hackathon_rag_bridge_e2e_result.json",
    [string]$StatePath = ".\.hackathon_rag_bridge_state.json"
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.Net.Http

function U {
    param([Parameter(Mandatory = $true)][string]$Text)
    return [regex]::Unescape($Text)
}

if (-not $FilePath) {
    $FilePath = Join-Path $env:USERPROFILE (U "Desktop\\\u7b2c\u4e00\u5c4aAI\u5168\u6808\u9ed1\u5ba2\u677e\u8d5b\u9898.pdf")
}

if (-not $Question) {
    $Question = U "\u8bf7\u6982\u62ec\u8fd9\u4efd\u6587\u6863\u7684\u8d5b\u9898\u8981\u6c42"
}

if (-not $ApiKey) {
    throw "RAGFLOW_API_KEY is required. Set `$env:RAGFLOW_API_KEY or pass -ApiKey."
}

if (-not (Test-Path -LiteralPath $FilePath)) {
    throw "File not found: $FilePath"
}

$BaseUrl = $BaseUrl.TrimEnd("/")
$ApiBase = "$BaseUrl/api/v1"
$Headers = @{ Authorization = "Bearer $ApiKey" }

function Invoke-RagflowJson {
    param(
        [Parameter(Mandatory = $true)][string]$Method,
        [Parameter(Mandatory = $true)][string]$Path,
        [object]$Body = $null
    )

    $uri = "$ApiBase$Path"
    $params = @{
        Method = $Method
        Uri = $uri
        Headers = $Headers
        TimeoutSec = 120
    }

    if ($null -ne $Body) {
        $params.ContentType = "application/json; charset=utf-8"
        $params.Body = ($Body | ConvertTo-Json -Depth 30)
    }

    $response = Invoke-RestMethod @params
    if ($null -ne $response.code -and $response.code -ne 0) {
        throw "RAGFlow API error on $Method $Path : code=$($response.code), message=$($response.message)"
    }
    return $response
}

function Upload-RagflowDocument {
    param(
        [Parameter(Mandatory = $true)][string]$DatasetId,
        [Parameter(Mandatory = $true)][string]$Path
    )

    $client = [System.Net.Http.HttpClient]::new()
    $client.Timeout = [TimeSpan]::FromMinutes(10)
    $client.DefaultRequestHeaders.Authorization = [System.Net.Http.Headers.AuthenticationHeaderValue]::new("Bearer", $ApiKey)

    $form = [System.Net.Http.MultipartFormDataContent]::new()
    $stream = [System.IO.File]::OpenRead($Path)
    try {
        $fileContent = [System.Net.Http.StreamContent]::new($stream)
        $fileContent.Headers.ContentType = [System.Net.Http.Headers.MediaTypeHeaderValue]::Parse("application/pdf")
        $form.Add($fileContent, "file", [System.IO.Path]::GetFileName($Path))

        $response = $client.PostAsync("$ApiBase/datasets/$DatasetId/documents", $form).GetAwaiter().GetResult()
        $text = $response.Content.ReadAsStringAsync().GetAwaiter().GetResult()
        if (-not $response.IsSuccessStatusCode) {
            throw "Upload failed: HTTP $([int]$response.StatusCode) $text"
        }
        $payload = $text | ConvertFrom-Json
        if ($null -ne $payload.code -and $payload.code -ne 0) {
            throw "Upload API error: code=$($payload.code), message=$($payload.message)"
        }
        return $payload
    }
    finally {
        $stream.Dispose()
        $form.Dispose()
        $client.Dispose()
    }
}

function Get-FirstText {
    param([object]$Value)
    if ($null -eq $Value) { return "" }
    return [string]$Value
}

Write-Host "RAGFlow API base: $ApiBase"
Write-Host "Dataset: $DatasetName"
Write-Host "File: $FilePath"

$health = Invoke-RestMethod -Uri "$BaseUrl/v1/system/healthz" -TimeoutSec 20
Write-Host "Health: $($health | ConvertTo-Json -Compress)"

$parserConfig = @{
    layout_recognize = "DeepDOC"
    chunk_token_num = 650
    delimiter = ("`n!?;" + (U "\u3002\uff1b\uff01\uff1f"))
}

$datasetBody = @{
    name = $DatasetName
    chunk_method = "naive"
    parser_config = $parserConfig
    permission = "me"
}

$dataset = (Invoke-RagflowJson -Method POST -Path "/datasets" -Body $datasetBody).data
$datasetId = $dataset.id
Write-Host "Created dataset: $datasetId"

$upload = Upload-RagflowDocument -DatasetId $datasetId -Path $FilePath
$documents = @($upload.data)
if ($documents.Count -eq 0) {
    throw "Upload returned no documents."
}
$documentIds = @($documents | ForEach-Object { $_.id } | Where-Object { $_ })
Write-Host "Uploaded documents: $($documentIds -join ', ')"

Invoke-RagflowJson -Method POST -Path "/datasets/$datasetId/chunks" -Body @{ document_ids = $documentIds } | Out-Null
Write-Host "Parsing started."

$deadline = (Get-Date).AddSeconds($TimeoutSeconds)
$finalDocs = @{}
while ((Get-Date) -lt $deadline) {
    $allDone = $true
    foreach ($documentId in $documentIds) {
        $docsPayload = Invoke-RagflowJson -Method GET -Path "/datasets/$datasetId/documents?id=$documentId"
        $doc = @($docsPayload.data.docs)[0]
        if ($null -eq $doc) {
            $allDone = $false
            continue
        }
        $run = ([string]$doc.run).ToUpperInvariant()
        $progress = Get-FirstText $doc.progress
        $message = Get-FirstText $doc.progress_msg
        Write-Host ("Parse status {0}: {1} {2} {3}" -f $documentId, $run, $progress, $message)
        if ($run -eq "FAIL" -or $run -eq "CANCEL") {
            throw "Parsing failed for $documentId : $($doc | ConvertTo-Json -Depth 8)"
        }
        if ($run -ne "DONE") {
            $allDone = $false
        } else {
            $finalDocs[$documentId] = $doc
        }
    }
    if ($allDone) { break }
    Start-Sleep -Seconds 5
}

if ($finalDocs.Count -lt $documentIds.Count) {
    throw "Timed out waiting for parsing to finish."
}

Write-Host "Parsing finished."

$allChunks = @()
foreach ($documentId in $documentIds) {
    $page = 1
    $documentChunkCount = 0
    while ($true) {
        $chunkPayload = Invoke-RagflowJson -Method GET -Path "/datasets/$datasetId/documents/$documentId/chunks?page=$page&page_size=100"
        $chunks = @($chunkPayload.data.chunks)
        foreach ($chunk in $chunks) {
            $documentChunkCount += 1
            $pageNumber = $null
            if ($chunk.positions -and $chunk.positions.Count -gt 0) {
                $pageNumber = $chunk.positions[0][0]
            }
            $allChunks += [ordered]@{
                chunk_id = $chunk.id
                textbook = $chunk.docnm_kwd
                document_id = $chunk.document_id
                page = $pageNumber
                content = $chunk.content
                positions = $chunk.positions
            }
        }
        $total = [int]($chunkPayload.data.total)
        if ($documentChunkCount -ge $total -or $chunks.Count -eq 0) { break }
        $page += 1
    }
}

Write-Host "Exported chunks: $($allChunks.Count)"
if ($allChunks.Count -eq 0) {
    throw "No chunks exported."
}

$notFoundAnswer = U "\u5f53\u524d\u77e5\u8bc6\u5e93\u4e2d\u672a\u627e\u5230\u76f8\u5173\u4fe1\u606f"
$opener = U "\u8bf7\u63d0\u51fa\u6559\u6750\u76f8\u5173\u95ee\u9898\u3002"
$promptText = (
    (U "\u4f60\u662f\u5b66\u79d1\u6559\u6750 RAG \u7cbe\u51c6\u95ee\u7b54\u52a9\u624b\u3002") + "`n`n" +
    (U "\u53ea\u5141\u8bb8\u57fa\u4e8e\u4e0b\u9762\u77e5\u8bc6\u5e93\u4e0a\u4e0b\u6587\u56de\u7b54\uff0c\u4e0d\u5f97\u4f7f\u7528\u81ea\u8eab\u77e5\u8bc6\u8865\u5145\u3001\u731c\u6d4b\u6216\u7f16\u9020\u3002") + "`n`n" +
    (U "\u77e5\u8bc6\u5e93\u4e0a\u4e0b\u6587\uff1a") + "`n{knowledge}`n`n" +
    (U "\u56de\u7b54\u89c4\u5219\uff1a") + "`n" +
    "1. " + (U "\u6bcf\u4e2a\u5173\u952e\u7ed3\u8bba\u5fc5\u987b\u5e26\u539f\u6587\u5f15\u7528\u3002") + "`n" +
    "2. " + (U "\u5f15\u7528\u683c\u5f0f\u5fc5\u987b\u4e25\u683c\u4e3a [\u6559\u6750\u540d\u79f0, \u7b2cX\u7ae0, \u7b2cX\u9875]\u3002") + "`n" +
    "3. " + (U "\u5982\u679c\u4e0a\u4e0b\u6587\u4e2d\u627e\u4e0d\u5230\u7b54\u6848\uff0c\u53ea\u56de\u590d\uff1a") + $notFoundAnswer + "`n" +
    "4. " + (U "\u56de\u7b54\u5e94\u7b80\u6d01\u3001\u76f4\u63a5\uff0c\u4f18\u5148\u4f7f\u7528\u4e2d\u6587\u3002")
)

$chatBody = @{
    name = "hackathon_e2e_chat_$((Get-Date).ToString('yyyyMMdd_HHmmss'))"
    dataset_ids = @($datasetId)
    llm = @{
        temperature = 0.1
        top_p = 0.3
        presence_penalty = 0.1
        frequency_penalty = 0.1
        max_tokens = 2048
    }
    prompt = @{
        prompt = $promptText
        variables = @(@{ key = "knowledge"; optional = $false })
        empty_response = $notFoundAnswer
        opener = $opener
        show_quote = $true
        top_n = 5
        top_k = 1024
        similarity_threshold = 0.2
        keywords_similarity_weight = 0.7
    }
}

$chat = (Invoke-RagflowJson -Method POST -Path "/chats" -Body $chatBody).data
$chatId = $chat.id
Write-Host "Created chat: $chatId"

$session = (Invoke-RagflowJson -Method POST -Path "/chats/$chatId/sessions" -Body @{ name = "Hackathon E2E Session" }).data
$sessionId = $session.id
Write-Host "Created session: $sessionId"

$answerPayload = (Invoke-RagflowJson -Method POST -Path "/chats/$chatId/completions" -Body @{
    question = $Question
    stream = $false
    session_id = $sessionId
}).data

$result = [ordered]@{
    base_url = $BaseUrl
    dataset_id = $datasetId
    document_ids = $documentIds
    chat_id = $chatId
    session_id = $sessionId
    chunk_count = $allChunks.Count
    sample_chunks = @($allChunks | Select-Object -First 5)
    question = $Question
    answer = $answerPayload.answer
    raw_reference = $answerPayload.reference
}

$state = [ordered]@{
    base_url = $BaseUrl
    dataset_id = $datasetId
    chat_id = $chatId
    documents = $finalDocs.Values
    document_ids = $documentIds
    chunk_count = $allChunks.Count
    updated_at = (Get-Date).ToString("o")
}

$json = $result | ConvertTo-Json -Depth 30
$json | Set-Content -LiteralPath $OutputPath -Encoding UTF8

$stateJson = $state | ConvertTo-Json -Depth 30
$stateJson | Set-Content -LiteralPath $StatePath -Encoding UTF8

Write-Host ""
Write-Host "E2E OK"
Write-Host "Result file: $OutputPath"
Write-Host "Bridge state file: $StatePath"
Write-Host "Answer:"
Write-Host $answerPayload.answer
