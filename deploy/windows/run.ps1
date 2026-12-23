# Runs one ChronoScope job for a scheduled task made by install.ps1: loads the secrets, keeps the log.
param([string] $Name, [ValidateSet('watch', 'listen', 'backup')] [string] $Job,
      [int] $Interval = 60, [int] $Port = 8787, [int] $Keep = 14, [string] $BackupDir)
$root = $PSScriptRoot
$log, $store = "$root\logs\$Name-$Job.log", "$root\stores\$Name"
foreach ($line in Get-Content "$root\config\$Name.env" -Encoding UTF8) {
    if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$') { Set-Item "env:$($Matches[1])" $Matches[2].Trim() }
}
$env:PYTHONUNBUFFERED, $env:PYTHONIOENCODING = '1', 'utf-8'
[Console]::OutputEncoding = [Text.Encoding]::UTF8

function Write-Log([string] $text) {
    if ((Test-Path $log) -and (Get-Item $log).Length -gt 10MB) { Move-Item $log "$log.old" -Force }
    Add-Content $log $text -Encoding UTF8
}
$jobArgs = switch ($Job) {
    'watch'  { 'watch', '--store', $store, '--config', "$root\config\$Name.yaml", '--interval', $Interval }
    'listen' { 'listen', '--store', $store, '--config', "$root\config\$Name.yaml", '--port', $Port
               if ($BackupDir) { '--backups', $BackupDir } }
    'backup' { 'backup', '--store', $store, '--out', $BackupDir, '--keep', $Keep }
}
Write-Log "$(Get-Date -Format s) $Job starts"
& "$root\app\Scripts\chronoscope.exe" pilot @jobArgs 2>&1 | ForEach-Object { Write-Log "$_" }
$code = $LASTEXITCODE
Write-Log "$(Get-Date -Format s) $Job ended with code $code"
exit $code
