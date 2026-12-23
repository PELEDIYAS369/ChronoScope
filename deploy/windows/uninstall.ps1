# Removes the scheduled tasks of one satellite. The program, data, backups and secrets stay; delete them yourself.
#Requires -RunAsAdministrator
param([Parameter(Mandatory)] [ValidatePattern('^[A-Za-z0-9][A-Za-z0-9_-]*$')] [string] $Name)
$ErrorActionPreference = 'Stop'
foreach ($job in 'watch', 'listen', 'backup') {
    $t = Get-ScheduledTask -TaskPath '\ChronoScope\' -TaskName "$Name-$job" -ErrorAction SilentlyContinue
    if ($t) { $t | Disable-ScheduledTask | Out-Null; $t | Stop-ScheduledTask; $t | Unregister-ScheduledTask -Confirm:$false; "removed $Name-$job" }
}
