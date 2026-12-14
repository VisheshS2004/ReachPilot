# PowerShell script demonstrating a full Part 5 run: POST /runs, tail SSE events, and POST /review.
param(
    [string]$ApiBase = "http://127.0.0.1:8000/api/v1",
    [string]$Role = "Senior Backend Engineer"
)

$ErrorActionPreference = "Stop"

# 1. Ensure at least one resume exists
$resumes = Invoke-RestMethod -Uri "$ApiBase/resumes" -Method Get
if (@($resumes).Count -eq 0) {
    Write-Host "No resumes found; uploading a sample DOCX resume..."
    $RepoRoot = Split-Path -Parent $PSScriptRoot
    $PythonExe = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"
    $sampleDocx = Join-Path $env:TEMP "demo_resume.docx"
    & $PythonExe -c "from docx import Document; d = Document(); d.add_paragraph('Sam Patel - Senior Backend Engineer with 7 years building Python, FastAPI, PostgreSQL, Kafka, and Docker distributed systems at PayScaleCloud.'); d.save(r'$sampleDocx')"
    $null = & curl.exe -s -f -F "label=Backend" -F "file=@$sampleDocx" "$ApiBase/resumes"
}

# 2. Post a run (one lead with verified mock email + one lead without an email)
$payload = @{
    role = $Role
    tone = "professional"
    resume_mode = "auto"
    send_mode = "draft"
    leads = @(
        @{
            url = "https://www.linkedin.com/in/jane-doe"
            name = "Jane Doe"
            company = "Acme Cloud"
            title = "VP of Engineering"
            notes = "Hiring staff backend engineers for our distributed Python data plane."
        },
        @{
            url = "https://www.linkedin.com/in/notfound-lead"
            name = "Alex Missing"
            company = "Example Corp"
        }
    )
} | ConvertTo-Json -Depth 5

$created = Invoke-RestMethod -Uri "$ApiBase/runs" -Method Post -ContentType "application/json" -Body $payload
$runId = $created.run_id
Write-Host "Created run: $runId"

# 3. Tail SSE events until awaiting_review or run_completed
Write-Host "Streaming SSE events from $ApiBase/runs/$runId/events ..."
$sseUrl = "$ApiBase/runs/$runId/events"
$currentEvent = ""
$reachedReview = $false
& curl.exe -s -N $sseUrl | ForEach-Object {
    $line = $_
    if ($line -like "event:*") {
        $currentEvent = $line.Substring(6).Trim()
    } elseif ($line -like "data:*") {
        $data = $line.Substring(5).Trim()
        Write-Host "[$currentEvent] $data"
        if ($currentEvent -eq "awaiting_review") {
            $reachedReview = $true
            break
        }
        if ($currentEvent -eq "run_completed" -or $currentEvent -eq "error") {
            break
        }
    }
}

# 4. Fetch run state and submit review for drafted / needs_attention leads
$runDetail = Invoke-RestMethod -Uri "$ApiBase/runs/$runId" -Method Get
if ($runDetail.status -eq "awaiting_review") {
    $decisions = @()
    foreach ($lead in $runDetail.leads) {
        if ($lead.status -eq "drafted" -or $lead.status -eq "needs_attention") {
            $decisions += @{
                lead_id = $lead.id
                action = "approve"
                acknowledge_risky = ($lead.email_status -eq "risky")
            }
        }
    }
    $reviewBody = @{ decisions = $decisions } | ConvertTo-Json -Depth 5
    Write-Host "Posting review approval for $($decisions.Count) lead(s)..."
    $finalRun = Invoke-RestMethod -Uri "$ApiBase/runs/$runId/review" -Method Post -ContentType "application/json" -Body $reviewBody
} else {
    $finalRun = $runDetail
}

Write-Host "`nFinal run status: $($finalRun.status)"
foreach ($lead in $finalRun.leads) {
    Write-Host " - $($lead.url) | status=$($lead.status) | email=$($lead.email) | mail_draft_id=$($lead.mail_draft_id)"
}
