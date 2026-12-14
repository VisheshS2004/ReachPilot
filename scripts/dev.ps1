# PowerShell 5.1+ script launching the 3 MCP servers, FastAPI API (via run_api.py), and Next.js frontend together.
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"
$RunApiScript = Join-Path $RepoRoot "scripts\run_api.py"

if (-not (Test-Path $PythonExe)) {
    throw "Backend virtualenv Python not found at $PythonExe. Run 'cd backend; uv sync --dev' first."
}
if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    throw "Frontend dependencies not found. Run 'cd frontend; npm install' first."
}

$ProfilePort = if ($env:PROFILE_MCP_PORT) { $env:PROFILE_MCP_PORT } else { "8101" }
$EmailPort = if ($env:EMAIL_MCP_PORT) { $env:EMAIL_MCP_PORT } else { "8102" }
$MailPort = if ($env:MAIL_MCP_PORT) { $env:MAIL_MCP_PORT } else { "8103" }

$McpModules = @(
    @{ Name = "profile_server"; Module = "mcp_servers.profile_server"; Port = $ProfilePort },
    @{ Name = "email_server";   Module = "mcp_servers.email_server";   Port = $EmailPort },
    @{ Name = "mail_server";    Module = "mcp_servers.mail_server";    Port = $MailPort }
)

$Processes = @()
try {
    foreach ($srv in $McpModules) {
        Write-Host "Starting $($srv.Name) on port $($srv.Port)..."
        $proc = Start-Process -FilePath $PythonExe `
            -ArgumentList "-m", $srv.Module `
            -WorkingDirectory $BackendDir `
            -PassThru -NoNewWindow
        $Processes += $proc
    }

    Write-Host "Starting FastAPI API (http://127.0.0.1:8000) via scripts/run_api.py..."
    $ApiProc = Start-Process -FilePath $PythonExe `
        -ArgumentList $RunApiScript `
        -WorkingDirectory $BackendDir `
        -PassThru -NoNewWindow
    $Processes += $ApiProc

    Write-Host "Starting Next.js frontend (http://localhost:3000)..."
    $FrontendProc = Start-Process -FilePath "npm.cmd" `
        -ArgumentList "run", "dev" `
        -WorkingDirectory $FrontendDir `
        -PassThru -NoNewWindow
    $Processes += $FrontendProc

    Write-Host "All services running. Frontend: http://localhost:3000 | API: http://127.0.0.1:8000/docs. Press Ctrl+C to stop."
    while ($true) {
        Start-Sleep -Seconds 2
        foreach ($proc in $Processes) {
            if ($proc.HasExited) {
                Write-Warning "Process $($proc.Id) exited with code $($proc.ExitCode)."
            }
        }
    }
} finally {
    Write-Host "Shutting down Outreach Agent dev processes..."
    foreach ($proc in $Processes) {
        if ($proc -and -not $proc.HasExited) {
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        }
    }
}
