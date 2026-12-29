# Copy the Voyagers of Nera world. start-server.ps1 calls it before every
# launch, and the daily task (install-daily-backup.ps1) calls it while the
# server runs. A running server is copied from a VSS snapshot of its volume,
# the Enshrouded pattern, so players are never kicked and no file is read
# while it changes. The snapshot is crash-consistent, so a save caught
# mid-autosave is possible, and the next day's copy covers it (COI-6335).
#
# Every copy names the date it ends: <stamp>-until-<yyyyMMdd>. A run deletes
# each copy whose end date has passed, so no copy outlives its name. The
# default of 7 days is the fleet's on-device ceiling (COI-4865). Anything
# meant to last longer goes to S3, not here.
param(
    [string]$InstallDir = 'X:\voyagers-of-nera',
    [string]$Dest = 'X:\voyagers-of-nera-backups',
    [ValidateRange(1, 7)]
    [int]$Days = 7,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
$src = Join-Path $InstallDir 'BoatGame\Saved\PersistedData'
$log = Join-Path $InstallDir 'ops\backup.log'

function Note($m) {
    $line = "$(Get-Date -Format s)  $(if ($DryRun) { '[dry] ' })$m"
    if ($DryRun) { $line } else { $line | Tee-Object -FilePath $log -Append }
}

$running = [bool](Get-Process 'BoatGameServer*' -ErrorAction SilentlyContinue)

$now = Get-Date
$target = Join-Path $Dest "$($now.ToString('yyyyMMdd-HHmmss'))-until-$($now.AddDays($Days).ToString('yyyyMMdd'))"

if (-not (Test-Path $src)) {
    Note "nothing to back up yet, $src does not exist"
} elseif ($DryRun) {
    Note "would copy $src -> $target"
} else {
    New-Item -ItemType Directory -Force -Path $Dest, (Split-Path $log) | Out-Null
    $shadow = $null
    $link = Join-Path $InstallDir 'ops\_snap'
    try {
        $from = $src
        if ($running) {
            $volume = (Split-Path -Qualifier $InstallDir) + '\'
            $r = Get-CimClass -ClassName Win32_ShadowCopy | Invoke-CimMethod -MethodName Create `
                    -Arguments @{ Volume = $volume; Context = 'ClientAccessible' }
            if ($r.ReturnValue -ne 0) { throw "VSS create returned $($r.ReturnValue)" }
            $shadow = Get-CimInstance Win32_ShadowCopy | Where-Object { $_.ID -eq $r.ShadowID }
            if (Test-Path $link) { cmd /c "rmdir `"$link`"" | Out-Null }
            cmd /c "mklink /d `"$link`" `"$($shadow.DeviceObject)\`"" | Out-Null
            $from = Join-Path $link ($src.Substring($volume.Length))
            if (-not (Test-Path $from)) { throw 'the save folder is not inside the snapshot' }
        }
        Copy-Item -Path $from -Destination $target -Recurse -Force
        $files = Get-ChildItem $target -Recurse -File
        $mb = [math]::Round((($files | Measure-Object Length -Sum).Sum) / 1MB, 2)
        Note "backup ok -> $target ($($files.Count) files, $mb MB, $(if ($running) { 'live snapshot' } else { 'server stopped' }))"
    } catch {
        Note "BACKUP FAILED: $($_.Exception.Message)"
        exit 1
    } finally {
        if (Test-Path $link) { cmd /c "rmdir `"$link`"" | Out-Null }
        if ($shadow) { $shadow | Remove-CimInstance }
    }
}

# Only directories carrying this script's own name shape are touched, so a
# hand-placed copy is never deleted.
$today = $now.ToString('yyyyMMdd')
Get-ChildItem $Dest -Directory -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -match '^\d{8}-\d{6}-until-(\d{8})$' -and $Matches[1] -lt $today } |
    ForEach-Object {
        if ($DryRun) { Note "would delete expired $($_.Name)"; return }
        Remove-Item $_.FullName -Recurse -Force
        Note "deleted expired $($_.Name)"
    }
exit 0
