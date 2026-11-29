<#
.SYNOPSIS
Registers (or removes) the Windows Task Scheduler task that runs `gplanner run` once a day.

.DESCRIPTION
Task Scheduler triggers on local time, not UTC. The Asia server resets at 20:00 UTC,
which is 3:00 PM in Boston under EST and 4:00 PM under EDT. A fixed 3:05 PM trigger
would fire an hour before the reset all summer, so the default is 4:10 PM, after the
reset all year (DESIGN.md section 13). Runs are idempotent, so the extra hour in winter
costs nothing.

The task runs .venv\Scripts\pythonw.exe -m gplanner.cli run in the repo folder, so no
console window opens. Output goes to logs\run.log. It runs only while you're logged
on, so no password is stored. A run missed while the PC was off or asleep starts as
soon as it's back, and a run never starts while another one is still going.

.PARAMETER At
Local time for the daily trigger. Default 16:10.

.PARAMETER TaskName
Name of the task in Task Scheduler. Default "gplanner daily run".

.PARAMETER WakeToRun
Also wake the PC from sleep to run.

.PARAMETER Unregister
Remove the task instead of creating it.

.EXAMPLE
powershell -ExecutionPolicy Bypass -File tools\schedule_windows.ps1

.EXAMPLE
powershell -ExecutionPolicy Bypass -File tools\schedule_windows.ps1 -Unregister
#>
[CmdletBinding()]
param(
    [string]$At = "16:10",
    [string]$TaskName = "gplanner daily run",
    [switch]$WakeToRun,
    [switch]$Unregister
)

$ErrorActionPreference = "Stop"

if ($Unregister) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Output "Removed the task '$TaskName'."
    return
}

$Root = Split-Path -Parent $PSScriptRoot
$Pythonw = Join-Path $Root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $Pythonw)) {
    throw "No $Pythonw. Create the venv and run pip install -e "".[dev]"" first."
}
if (-not (Test-Path (Join-Path $Root ".env"))) {
    throw "No .env in $Root. Copy .env.example and fill it in first."
}

$Action = New-ScheduledTaskAction -Execute $Pythonw -Argument "-m gplanner.cli run" `
    -WorkingDirectory $Root
$Trigger = New-ScheduledTaskTrigger -Daily -At $At
# Windows PowerShell can write the start time in UTC ("...T21:10:00Z"), which ticks
# "Synchronize across time zones" and pins the task to that UTC instant. Write the
# local clock time with no offset, so it fires at $At local time on both sides of DST.
$Trigger.StartBoundary = (Get-Date $At).ToString("yyyy-MM-dd'T'HH:mm:ss")
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 30) -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -WakeToRun:$WakeToRun
$Principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) `
    -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Trigger `
    -Settings $Settings -Principal $Principal -Force `
    -Description "gplanner: sync the roster and needs, then write the day's Notion page." | Out-Null

$Next = (Get-ScheduledTaskInfo -TaskName $TaskName).NextRunTime
Write-Output "Registered '$TaskName': daily at $At local time. Next run: $Next."
Write-Output "Log: $(Join-Path $Root 'logs\run.log')"
Write-Output "Run it now with: Start-ScheduledTask -TaskName '$TaskName'"
