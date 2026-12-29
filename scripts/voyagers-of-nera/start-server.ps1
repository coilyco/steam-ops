# Idempotent launcher for the Voyagers of Nera dedicated server (COI-6333).
# Order: update, back up the stopped world, check the config, launch.
#
# The config check is a gate, unlike the Enshrouded launcher's. The server
# reads its INI files without complaint, and a blank HostServerPassword lists
# the world openly for any player. Refusing to boot is the safe failure here.
# A failed update or backup still launches, because neither makes the world
# worse than it was.
#
# Spawned through WMI so the server outlives an SSH session that started it.
param(
    [string]$InstallDir = 'X:\voyagers-of-nera',
    # Empty means the first of python or py on PATH. The tower has only python.
    [string]$Python = '',
    # The address clients are told to join. The server advertises its WAN IP
    # by default, and with no router forward a LAN or tailnet client times out.
    [string]$AdvertiseIp = '',
    # Appended verbatim to the server command line, for diagnostics such as
    # -LogCmds. Logged in full, so it must never carry a secret.
    [string]$ExtraArgs = '',
    [switch]$SkipUpdate,
    [switch]$DryRun
)
$ErrorActionPreference = 'Stop'
$opsDir = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Definition }
$exe = Join-Path $InstallDir 'BoatGame\Binaries\Win64\BoatGameServer-Win64-Shipping.exe'
$configDir = Join-Path $InstallDir 'BoatGame\Saved\PersistedData\CustomConfig'
$log = Join-Path $InstallDir 'ops\launcher.log'
# -LoggingInShippingEnabled writes BoatGame\Saved\Logs, the only record of a
# failed boot. Treehouse warns the logs grow large, which the restart rotation
# is expected to bound.
$serverArgs = '-log -LoggingInShippingEnabled=true'
if ($ExtraArgs) { $serverArgs = "$serverArgs $ExtraArgs" }

function Note($m) {
    $line = "$(Get-Date -Format s)  $(if ($DryRun) { '[dry] ' })$m"
    if ($DryRun) { $line } else {
        New-Item -ItemType Directory -Force -Path (Split-Path $log) | Out-Null
        $line | Tee-Object -FilePath $log -Append
    }
}

function RunChild($script, $extra) {
    # Continue here, because under Stop one stderr line from the child would
    # throw and skip the launch.
    $ErrorActionPreference = 'Continue'
    $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $opsDir $script),
           '-InstallDir', $InstallDir) + $extra
    if ($DryRun) { $a += '-DryRun' }
    # Out-Host keeps the Note lines out of the return value, which otherwise
    # carries them beside the exit code and reads as a failure every time.
    & powershell.exe @a 2>&1 | ForEach-Object { Note "  $_" } | Out-Host
    return $LASTEXITCODE
}

$p = Get-Process 'BoatGameServer*' -ErrorAction SilentlyContinue
if ($p -and -not $DryRun) { Note "already running pid=$($p.Id -join ','), nothing to do"; exit 0 }

if ($SkipUpdate) { Note 'update skipped by the caller' }
elseif ((RunChild 'update-server.ps1' @()) -ne 0) { Note 'update FAILED, launching the installed build' }

if ((RunChild 'backup-savegame.ps1' @()) -ne 0) { Note 'backup FAILED, launching anyway' }

if (-not (Test-Path $exe)) { Note "REFUSED: no server binary at $exe"; exit 1 }

# A first launch has no CustomConfig yet. The server writes it on first run,
# so the operator does that one boot by hand per docs, sets the password, and
# only then uses this launcher.
if (-not $Python) {
    $found = Get-Command python, py -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if (-not $found) { Note 'REFUSED: no python or py on PATH to run the config check'; exit 1 }
    $Python = $found.Source
}
$ErrorActionPreference = 'Continue'
$why = @(& $Python (Join-Path $opsDir 'check_config.py') $configDir 2>&1 | ForEach-Object { "$_" })
$rc = $LASTEXITCODE
$ErrorActionPreference = 'Stop'
$why | ForEach-Object { Note $_ }
if ($rc -ne 0) { Note "REFUSED: config check exit=$rc, the server was not started"; exit 1 }

if ($DryRun) { Note "would launch $exe $serverArgs"; exit 0 }

Note "launching $exe $serverArgs"
$create = @{ CommandLine = "`"$exe`" $serverArgs"; CurrentDirectory = $InstallDir }
if ($AdvertiseIp) {
    # Scoped to this one process. Treehouse warns that a machine-wide
    # EOS_OVERRIDE_HOST_IP redirects every EOS game on the host. The block
    # carries the whole caller environment, so the server loses nothing it had.
    $vars = @(Get-ChildItem env: | Where-Object { $_.Name -ne 'EOS_OVERRIDE_HOST_IP' } |
        ForEach-Object { "$($_.Name)=$($_.Value)" }) + "EOS_OVERRIDE_HOST_IP=$AdvertiseIp"
    $create.ProcessStartupInformation = New-CimInstance -ClassName Win32_ProcessStartup `
        -ClientOnly -Property @{ EnvironmentVariables = [string[]]$vars }
    Note "advertising $AdvertiseIp to clients"
}
$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments $create
if ($r.ReturnValue -ne 0) { Note "WMI create FAILED rc=$($r.ReturnValue)"; exit 1 }

Start-Sleep -Seconds 20
$p = Get-Process 'BoatGameServer*' -ErrorAction SilentlyContinue
if ($p) { Note "started pid=$($p.Id -join ',')"; exit 0 }
Note "started then died, read $(Join-Path $InstallDir 'BoatGame\Saved\Logs')"
exit 1
