# PowerShell 5.1+ script to launch all three MCP servers (profile, email, mail) over streamable HTTP.
$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$PythonExe = Join-Path $BackendDir ".venv\Scripts\python.exe"

if (-not (Test-Path $PythonExe)) {
    throw "Backend virtualenv Python not found at $PythonExe. Run 'uv sync' or install dependencies first."
}

$ProfilePort = if ($env:PROFILE_MCP_PORT) { $env:PROFILE_MCP_PORT } else { "8101" }
$EmailPort = if ($env:EMAIL_MCP_PORT) { $env:EMAIL_MCP_PORT } else { "8102" }
$MailPort = if ($env:MAIL_MCP_PORT) { $env:MAIL_MCP_PORT } else { "8103" }

$Servers = @(
    @{ Name = "profile_server"; Module = "mcp_servers.profile_server"; Port = $ProfilePort },
    @{ Name = "email_server";   Module = "mcp_servers.email_server";   Port = $EmailPort },
    @{ Name = "mail_server";    Module = "mcp_servers.mail_server";    Port = $MailPort }
)

$Processes = @()
Push-Location $BackendDir
try {
    foreach ($srv in $Servers) {
        Write-Host "Starting $($srv.Name) on port $($srv.Port)..."
        $proc = Start-Process -FilePath $PythonExe -ArgumentList "-m", $srv.Module -PassThru -NoNewWindow
        $Processes += $proc
    }

    Write-Host "All MCP servers started. Press Ctrl+C to stop."
    while ($true) {
        Start-Sleep -Seconds 1
        foreach ($proc in $Processes) {
            if ($proc.HasExited) {
                Write-Warning "MCP process $($proc.Id) exited with code $($proc.ExitCode)."
            }
        }
    }
} finally {
    Write-Host "Stopping MCP servers..."
    foreach ($proc in $Processes) {
        if ($proc -and -not $proc.HasExited) {
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        }
    }
    Pop-Location
}
