# Write HostServerPassword into the host INI from SSM, with the server stopped
# (COI-6333). The password never touches the repo, argv, or the log.
#
# Edits that one line and nothing else, because the server owns the rest of
# the file. Writes with no BOM, since PowerShell 5.1's -Encoding UTF8 adds one.
param(
    [string]$InstallDir = 'X:\voyagers-of-nera',
    [string]$Parameter = '/coilysiren/voyagers-of-nera/server-password',
    # Read the value from stdin instead of SSM, for a host whose own AWS login
    # has lapsed: the operator pipes it in from a host that can read SSM.
    [switch]$FromStdin
)
$ErrorActionPreference = 'Stop'
$ini = Join-Path $InstallDir 'BoatGame\Saved\PersistedData\CustomConfig\CustomHostServerUserSettings.ini'

if (Get-Process 'BoatGameServer*' -ErrorAction SilentlyContinue) {
    throw 'the server is running, and it rewrites its INI on shutdown, so stop it first'
}
if (-not (Test-Path $ini)) { throw "no $ini yet, run the server once so it writes its config" }

if ($FromStdin) {
    $password = "$([Console]::In.ReadLine())".Trim()
    if (-not $password) { throw 'nothing arrived on stdin' }
} else {
    $password = "$(& aws ssm get-parameter --name $Parameter --with-decryption --query Parameter.Value --output text)".Trim()
    if ($LASTEXITCODE -ne 0 -or -not $password) { throw "could not read $Parameter from SSM" }
}
if ($password -notmatch '^[A-Za-z0-9]+$') { throw "$Parameter must be letters and digits only" }

$lines = [System.IO.File]::ReadAllLines($ini)
$hit = $false
$lines = $lines | ForEach-Object {
    if ($_ -match '^\s*HostServerPassword\s*=') { $hit = $true; "HostServerPassword=$password" } else { $_ }
}
if (-not $hit) { throw "$ini has no HostServerPassword line to set" }
[System.IO.File]::WriteAllLines($ini, [string[]]$lines, (New-Object System.Text.UTF8Encoding $false))
"HostServerPassword set from $(if ($FromStdin) { 'stdin' } else { $Parameter })"
