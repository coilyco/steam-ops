# SteamCMD app_update for the Voyagers of Nera dedicated server (app 3937860),
# called by start-server.ps1 before every launch. The server must be stopped,
# because SteamCMD cannot replace files the server holds open. Exit 0 when
# SteamCMD reports success, 1 otherwise. Patterned on enshrouded/ops.
param(
    [switch]$Validate,
    [switch]$DryRun,
    [string]$InstallDir = 'X:\voyagers-of-nera',
    [string]$SteamCmd = 'C:\steamcmd\steamcmd.exe',
    [int]$Attempts = 3,
    [int]$RetrySeconds = 30,
    [int]$TimeoutMinutes = 20
)
$ErrorActionPreference = 'Continue'
$app = '3937860'

function Say($m) { "$(if ($DryRun) { '[dry] ' })$m" }

$manifest = Join-Path $InstallDir "steamapps\appmanifest_$app.acf"
function BuildId {
    if (-not (Test-Path $manifest)) { return 'none' }
    $m = Select-String -Path $manifest -Pattern '"buildid"\s+"(\d+)"'
    if ($m) { $m.Matches[0].Groups[1].Value } else { 'unreadable' }
}

$argv = @('+force_install_dir', $InstallDir, '+login', 'anonymous', '+app_update', $app)
if ($Validate) { $argv += 'validate' }
$argv += '+quit'

Say "build before=$(BuildId)"
if ($DryRun) {
    Say "would run: $SteamCmd $($argv -join ' ')"
    Say "steamcmd present: $(Test-Path $SteamCmd)"
    exit 0
}

# Retries cover a SteamCMD that just self-updated, which fails its first run
# with 'Missing configuration', and a network still coming up at boot.
$out = Join-Path $env:TEMP "von-steamcmd-$PID.log"
$ok = $false
for ($attempt = 1; $attempt -le $Attempts -and -not $ok; $attempt++) {
    if ($attempt -gt 1) { Start-Sleep -Seconds $RetrySeconds }
    Remove-Item $out -ErrorAction SilentlyContinue
    $p = Start-Process -FilePath $SteamCmd -ArgumentList $argv -NoNewWindow -PassThru `
            -RedirectStandardOutput $out
    # Touching Handle before exit is what makes ExitCode readable on 5.1.
    $null = $p.Handle
    if (-not $p.WaitForExit($TimeoutMinutes * 60 * 1000)) {
        Say "steamcmd attempt $attempt still running after $TimeoutMinutes min, killing it"
        Stop-Process -Id $p.Id -Force -Confirm:$false -ErrorAction SilentlyContinue
        continue
    }
    $text = if (Test-Path $out) { Get-Content $out -Raw } else { '' }
    $text -split "`r?`n" | Where-Object { $_ -match 'Success|ERROR|fully installed|up to date' } |
        ForEach-Object { Say "  $_" }
    $ok = $text -match "Success! App '$app'"
    Say "steamcmd attempt $attempt exit=$($p.ExitCode) ok=$ok"
}
Remove-Item $out -ErrorAction SilentlyContinue

Say "build after=$(BuildId)"
if ($ok) { exit 0 } else { exit 1 }
