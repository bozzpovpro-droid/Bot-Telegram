param(
    [string]$WorkDir = (Split-Path -Parent $MyInvocation.MyCommand.Path),
    [int]$RestartDelaySeconds = 5
)

$ErrorActionPreference = "Stop"

Set-Location $WorkDir

$botScript = Join-Path $WorkDir "pov.py"
$venvPython = Join-Path $WorkDir ".venv\Scripts\python.exe"
$logFile = Join-Path $WorkDir "telegram_bot_runner.log"

if (Test-Path $venvPython) {
    $pythonBin = $venvPython
} else {
    $pythonBin = "python"
}

function Write-RunnerLog {
    param([string]$Message)

    $timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    Add-Content -Path $logFile -Value "[$timestamp] $Message"
}

if (-not (Test-Path $botScript)) {
    Write-RunnerLog "Bot script not found: $botScript"
    throw "Bot script not found: $botScript"
}

try {
    if ($pythonBin -eq "python") {
        Get-Command python -ErrorAction Stop | Out-Null
    }
} catch {
    Write-RunnerLog "Python was not found. Install Python or create .venv first."
    throw "Python was not found. Install Python or create .venv first."
}

while ($true) {
    Write-RunnerLog "Starting Telegram bot with `"$pythonBin`"."

    & $pythonBin $botScript --telegram-bot *>> $logFile
    $exitCode = $LASTEXITCODE

    Write-RunnerLog "Bot stopped with exit code $exitCode."
    Write-RunnerLog "Restarting in $RestartDelaySeconds seconds."
    Start-Sleep -Seconds $RestartDelaySeconds
}
