param(
    [string]$TaskName = "TelegramDownloadBot",
    [string]$WorkDir = (Split-Path -Parent $MyInvocation.MyCommand.Path),
    [ValidateSet("Logon", "Startup")]
    [string]$Trigger = "Logon",
    [switch]$StartNow,
    [switch]$ForceStartup
)

$ErrorActionPreference = "Stop"

$launcherPath = Join-Path $WorkDir "run_telegram_bot_forever.bat"
if (-not (Test-Path $launcherPath)) {
    throw "Launcher not found: $launcherPath"
}

$cmdPath = Join-Path $env:WINDIR "System32\cmd.exe"
if (-not (Test-Path $cmdPath)) {
    throw "cmd.exe not found: $cmdPath"
}

Import-Module ScheduledTasks -ErrorAction Stop

$action = New-ScheduledTaskAction `
    -Execute $cmdPath `
    -Argument "/c `"$launcherPath`"" `
    -WorkingDirectory $WorkDir

if ($Trigger -eq "Startup") {
    if (-not $ForceStartup) {
        throw (
            "Startup mode runs the bot as SYSTEM, which usually cannot access your Edge/Chrome cookies. " +
            "That breaks some TikTok downloads. Use the default -Trigger Logon instead, or rerun with -ForceStartup if you really want SYSTEM mode."
        )
    }
    $taskTrigger = New-ScheduledTaskTrigger -AtStartup
    $principal = New-ScheduledTaskPrincipal `
        -UserId "SYSTEM" `
        -LogonType ServiceAccount `
        -RunLevel Highest
} else {
    $currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
    $taskTrigger = New-ScheduledTaskTrigger -AtLogOn -User $currentUser
    $principal = New-ScheduledTaskPrincipal `
        -UserId $currentUser `
        -LogonType Interactive `
        -RunLevel Highest
}

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -MultipleInstances IgnoreNew `
    -StartWhenAvailable

Write-Host "Creating scheduled task: $TaskName"
Write-Host "Trigger: $Trigger"
Write-Host "Target: $launcherPath"
if ($Trigger -eq "Logon") {
    Write-Host "Run as user: $currentUser"
} else {
    Write-Host "Run as user: SYSTEM"
    Write-Host "Warning: SYSTEM may not be able to read browser cookies for TikTok."
}

try {
    $existingTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($existingTask) {
        $existingUser = $existingTask.Principal.UserId
        $existingLogonType = $existingTask.Principal.LogonType
        Write-Host "Replacing existing task: $TaskName"
        if ($existingUser) {
            Write-Host "Previous user: $existingUser ($existingLogonType)"
        }
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    }

    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $action `
        -Trigger $taskTrigger `
        -Principal $principal `
        -Settings $settings `
        | Out-Null
} catch {
    $message = $_.Exception.Message
    if ($message -match "access is denied|administrator") {
        $retry = "powershell -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Trigger $Trigger -StartNow"
        if ($ForceStartup) {
            $retry += " -ForceStartup"
        }
        throw "Access is denied while creating the task. Run PowerShell as Administrator, then run:`n`n$retry"
    }
    throw "Failed to create scheduled task. $message"
}

Write-Host "Scheduled task installed: $TaskName"
if ($Trigger -eq "Logon") {
    Write-Host "Recommended mode enabled: the bot will run under your Windows account after sign-in."
}

if ($StartNow) {
    Start-ScheduledTask -TaskName $TaskName
    Write-Host "Scheduled task started: $TaskName"
}
