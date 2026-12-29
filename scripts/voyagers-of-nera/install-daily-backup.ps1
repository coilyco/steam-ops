# Registers the `Voyagers of Nera Daily Backup` task, enabled, idempotent
# (COI-6335). It backs the world up while the server runs, with no restart,
# since Kai turned the tower's daily restarts off (COI-6341). Run elevated.
#
# 03:30 sits clear of Enshrouded's 03:00 backup, because both take a VSS
# snapshot of X: and two at once can fail.
param([string]$At = '03:30')
$ErrorActionPreference = 'Stop'
$opsDir = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Definition }
$name = 'Voyagers of Nera Daily Backup'

$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$(Join-Path $opsDir 'backup-savegame.ps1')`""
$trigger = New-ScheduledTaskTrigger -Daily -At $At
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal -Force | Out-Null
$task = Get-ScheduledTask -TaskName $name
"registered: $name, state=$($task.State), next=$(($task | Get-ScheduledTaskInfo).NextRunTime)"
