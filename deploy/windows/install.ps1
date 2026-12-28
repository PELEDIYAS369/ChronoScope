<#
.SYNOPSIS
  Keeps ChronoScope running for one satellite on Windows. Setup and use: docs/OPERATIONS.md

.DESCRIPTION
  Installs ChronoScope into C:\ProgramData\ChronoScope and makes three scheduled tasks under \ChronoScope\:
  NAME-watch (live mode) and NAME-listen (web page), started with Windows and looked at every minute, so that one
  that ended starts again; and NAME-backup, every night. They run as LOCAL SERVICE, an account with few rights.
  Only administrators can open the folder. Run the new version's copy again to update, or the old one's to go back: it makes a
  backup first, and settings, data and secrets are kept.

.EXAMPLE
  .\install.ps1 -Name mysat -Config C:\work\mysat.yaml
#>
#Requires -RunAsAdministrator
[CmdletBinding()]
param(
    [Parameter(Mandatory)] [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_-]*$')] [string] $Name,
    [string] $Config,                                          # needed the first time; copied into the folder
    [string] $Root = "$env:ProgramData\ChronoScope",
    [string] $BackupDir,                                       # default: ROOT\backups; best on another disk
    [int] $Interval = 60,
    [int] $Port = 8787,                                        # another one for each satellite
    [int] $Keep = 14,
    [string] $BackupAt = '02:30',
    [string] $Python = 'python'
)
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path "$PSScriptRoot\..\..").Path
$admins, $system, $service = '*S-1-5-32-544', '*S-1-5-18', '*S-1-5-19'   # numbers: the names depend on the language
$folder = '\ChronoScope\'

function Invoke-Checked([string] $exe) {
    & $exe @args
    if ($LASTEXITCODE -ne 0) { throw "$exe $args ended with code $LASTEXITCODE" }
}
function Set-Access([string] $path, [string] $serviceRights) {
    Invoke-Checked icacls $path /setowner $admins /Q | Out-Null
    Invoke-Checked icacls $path /inheritance:r /grant:r "${admins}:(OI)(CI)F" "${system}:(OI)(CI)F" "${service}:(OI)(CI)$serviceRights" /Q | Out-Null
}

# -- checks before anything changes
$base = & $Python -c "import sys; print(sys.base_prefix); sys.exit(sys.version_info < (3, 11))"
if ($LASTEXITCODE -ne 0) { throw "Python 3.11 or newer is needed; give its path with -Python" }
if ($base -like "$env:SystemDrive\Users\*") {
    throw "Python is installed for one user only ($base), where a service cannot read it. Install it again with 'Install for all users', then give its path with -Python."
}
$yaml = "$Root\config\$Name.yaml"
if ($Config) { $Config = (Resolve-Path $Config).Path }
elseif (-not (Test-Path $yaml)) { throw "Give the mapping file with -Config the first time" }

# -- an update keeps the settings that were given before, unless they are given again
$had = @{}
foreach ($t in Get-ScheduledTask -TaskPath $folder -ErrorAction SilentlyContinue | Where-Object { $_.TaskName -in "$Name-watch", "$Name-listen", "$Name-backup" }) {
    foreach ($m in [regex]::Matches($t.Actions[0].Arguments, '-(Interval|Port|Keep) (\d+)|-(BackupDir) "([^"]+)"')) {
        if ($m.Groups[1].Success) { $had[$m.Groups[1].Value] = $m.Groups[2].Value } else { $had['BackupDir'] = $m.Groups[4].Value }
    }
    if ($t.TaskName -eq "$Name-backup") { $had['BackupAt'] = ([datetime] $t.Triggers[0].StartBoundary).ToString('HH:mm') }
}
foreach ($k in $had.Keys) { if (-not $PSBoundParameters.ContainsKey($k)) { Set-Variable $k $had[$k] } }
if (-not $BackupDir) { $BackupDir = "$Root\backups" }

# -- a backup of every store, while live mode still runs. If it fails, nothing is changed.
$exe = "$Root\app\Scripts\chronoscope.exe"
if (Test-Path $exe) {
    foreach ($y in Get-Item "$Root\config\*.yaml") {   # not every folder: a store that was moved away after damage has no mapping file
        $store = "$Root\stores\$($y.BaseName)"
        if (Test-Path "$store\meta.json") { Invoke-Checked $exe pilot backup --store $store --out $BackupDir }
    }
}

# -- stop what runs, so that its files can be replaced. Every satellite: they share the program.
$running = @(Get-ScheduledTask -TaskPath $folder -ErrorAction SilentlyContinue | Where-Object State -ne 'Disabled')
$running | Disable-ScheduledTask | Out-Null
$running | Stop-ScheduledTask

try {
    # -- folders, closed to ordinary users before anything secret is written
    New-Item -ItemType Directory -Force $Root | Out-Null
    Set-Access $Root 'RX'
    foreach ($d in 'config', 'stores', 'logs') { New-Item -ItemType Directory -Force "$Root\$d" | Out-Null }
    New-Item -ItemType Directory -Force $BackupDir | Out-Null
    foreach ($d in "$Root\stores", "$Root\logs", $BackupDir) { Set-Access $d 'M' }

    # -- the program
    if (-not (Test-Path "$Root\app\Scripts\python.exe")) { Invoke-Checked $Python -m venv "$Root\app" }
    $py = "$Root\app\Scripts\python.exe"
    $what = "$repo[postgres,kafka,mqtt]"
    Invoke-Checked $py -m pip install --quiet --disable-pip-version-check $what
    Invoke-Checked $py -m pip install --quiet --disable-pip-version-check --force-reinstall --no-deps $what
    Copy-Item "$PSScriptRoot\run.ps1" "$Root\run.ps1" -Force

    # -- settings and secrets
    if ($Config -and $Config -ne $yaml) { Copy-Item $Config $yaml -Force }
    $secrets = "$Root\config\$Name.env"
    if (-not (Test-Path $secrets)) {
        $bytes = New-Object byte[] 24
        [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
        $token = -join ($bytes | ForEach-Object { $_.ToString('x2') })
        Set-Content $secrets -Encoding ASCII -Value @(
            '# Passwords and tokens that the mapping file names, one NAME=value per line. Restart the tasks after a change.',
            "CHRONOSCOPE_HOOK_TOKEN=$token")
    }

    # -- the tasks
    $who = New-ScheduledTaskPrincipal -UserId 'S-1-5-19' -LogonType ServiceAccount
    $rules = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $always = @((New-ScheduledTaskTrigger -AtStartup),
                (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 1)))
    $jobs = [ordered]@{
        watch  = @($always, "-Interval $Interval")
        listen = @($always, "-Port $Port -BackupDir `"$BackupDir`"")
        backup = @((New-ScheduledTaskTrigger -Daily -At $BackupAt), "-Keep $Keep -BackupDir `"$BackupDir`"")
    }
    foreach ($job in $jobs.Keys) {
        $action = New-ScheduledTaskAction -Execute "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" `
            -Argument "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$Root\run.ps1`" -Name $Name -Job $job $($jobs[$job][1])"
        Register-ScheduledTask -TaskPath $folder -TaskName "$Name-$job" -Action $action -Trigger $jobs[$job][0] `
            -Principal $who -Settings $rules -Force | Out-Null
    }
}
finally {  # also after a failed update: the other satellites go on
    foreach ($t in $running) { Enable-ScheduledTask -TaskPath $folder -TaskName $t.TaskName | Out-Null }
    foreach ($t in $running | Where-Object TaskName -notlike '*-backup') { Start-ScheduledTask -TaskPath $folder -TaskName $t.TaskName }
}
foreach ($job in 'watch', 'listen') { Start-ScheduledTask -TaskPath $folder -TaskName "$Name-$job" }

# -- say how it went
Write-Host "Waiting for the first round (up to 2 minutes)..."
$ErrorActionPreference = 'Continue'   # under Stop, Windows PowerShell ends here at the first "no store yet"
for ($i = 0; $i -lt 24; $i++) {
    Start-Sleep 5
    & $exe pilot status --store "$Root\stores\$Name" *> $null
    if ($LASTEXITCODE -eq 0) { break }
}
& $exe pilot status --store "$Root\stores\$Name"
$ok = $LASTEXITCODE -eq 0
$http = if (Select-String -Path "$Root\config\$Name.env" -Pattern '^\s*CHRONOSCOPE_TLS_CERT=.' -Quiet) { 'https' } else { 'http' }
Write-Host "Web page:  ${http}://localhost:$Port/  (the token is in $Root\config\$Name.env)"
Write-Host "Log:       $Root\logs\$Name-watch.log"
if (-not $ok) { Write-Warning "Live mode is not running well yet. The log says why; LOCAL SERVICE must be able to read your telemetry files." }
exit [int](-not $ok)
