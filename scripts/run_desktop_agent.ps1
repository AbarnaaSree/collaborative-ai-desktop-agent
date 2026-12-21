$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PythonPath = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$LogDirectory = Join-Path $ProjectRoot "logs\desktop-agent"

New-Item -ItemType Directory -Path $LogDirectory -Force | Out-Null

$LogFile = Join-Path $LogDirectory (
    "agent-" + (Get-Date -Format "yyyy-MM-dd") + ".log"
)

if (-not (Test-Path $PythonPath)) {
    throw "Virtual environment Python was not found: $PythonPath"
}

Set-Location $ProjectRoot

$ErrorActionPreference = "Continue"

while ($true) {

    "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Starting desktop agent" |
        Out-File -FilePath $LogFile -Append -Encoding utf8

    & $PythonPath -u -m local_agent.app.runner *>> $LogFile

    $AgentExitCode = $LASTEXITCODE

    "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Agent exited with code $AgentExitCode" |
        Out-File -FilePath $LogFile -Append -Encoding utf8

    if ($AgentExitCode -eq 0) {
        "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Agent exited normally. Supervisor stopping." |
            Out-File -FilePath $LogFile -Append -Encoding utf8
        break
    }

    if ($AgentExitCode -eq 78) {
        "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Authentication/configuration failure. Supervisor stopped. Correct the agent configuration and explicitly restart the supervisor." |
            Out-File -FilePath $LogFile -Append -Encoding utf8
        break
    }

    "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] Unexpected agent exit. Restarting in 5 seconds." |
        Out-File -FilePath $LogFile -Append -Encoding utf8

    Start-Sleep -Seconds 5
}
