# deploy/windows on a real Windows, following docs/OPERATIONS.md. Changes the computer: for throwaway machines only.
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path "$PSScriptRoot\..\..\..").Path
$root, $folder = "$env:ProgramData\ChronoScope", '\ChronoScope\'
$exe, $store = "$root\app\Scripts\chronoscope.exe", "$root\stores\demosat"
$python = (Get-Command python).Source

function Wait-Until([string] $what, [scriptblock] $test, [int] $seconds = 150) {
    $end = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $end) { try { if (& $test) { Write-Host "ok: $what"; return } } catch { }; Start-Sleep 2 }
    throw "never happened: $what"
}
function Assert([string] $what, [bool] $true_) { if (-not $true_) { throw "wrong: $what" }; Write-Host "ok: $what" }
function Get-Job([string] $job) {  # this job's own processes: the launcher and the Python below it
    @(Get-CimInstance Win32_Process | Where-Object { $_.Name -in 'python.exe', 'chronoscope.exe' -and $_.CommandLine -match "pilot $job " })
}
function Test-Page { (Invoke-WebRequest -UseBasicParsing "http://127.0.0.1:18787/health" -Headers @{Authorization = "Bearer $token"}).StatusCode -eq 200 }
function Install([string[]] $more = @()) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File "$repo\deploy\windows\install.ps1" -Name demosat -Port 18787 -Interval 5 -Python $python @more
    if ($LASTEXITCODE -ne 0) { throw 'install.ps1 failed' }
}

try {
    New-Item -ItemType Directory -Force "$root\config" | Out-Null   # the example's data lie beside its mapping file
    Copy-Item "$repo\examples\pilot\demosat.csv" "$root\config\"
    $later = (Get-Date).AddHours(12).ToString('HH:mm')   # so that the daily backup never comes in the middle of this test
    Install '-Config', "$repo\examples\pilot\demosat.yaml", '-BackupAt', $later
    $token = ((Get-Content "$root\config\demosat.env") -match '^CHRONOSCOPE_HOOK_TOKEN=')[0].Split('=')[1]
    Wait-Until 'the web page says live mode runs' { Test-Page }
    Wait-Until 'the web page reads the mapping file' { Select-String -Path "$root\logs\demosat-listen.log" -Pattern 'told when live mode stops' -Quiet }
    $p = (Get-Job watch)[0]
    Assert 'it runs as LOCAL SERVICE' ((Invoke-CimMethod $p -MethodName GetOwnerSid).Sid -eq 'S-1-5-19')
    $sids = (Get-Acl "$root\config\demosat.env").GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier]).IdentityReference.Value
    Assert 'ordinary users cannot read the secrets' (-not ($sids | Where-Object { $_ -notin 'S-1-5-32-544', 'S-1-5-18', 'S-1-5-19' }))

    $old = (Get-Job watch).ProcessId
    Get-Job watch | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Wait-Until 'live mode started again after a kill' { $now = (Get-Job watch).ProcessId; $now -and -not ($now | Where-Object { $_ -in $old }) }
    Wait-Until 'and runs well' { Test-Page }

    Start-ScheduledTask -TaskPath $folder -TaskName demosat-backup
    Wait-Until 'a backup was made while it runs' { @(Get-ChildItem "$root\backups\*.zip").Count -eq 1 }
    Wait-Until 'the backup task ended well' { (Get-ScheduledTaskInfo -TaskPath $folder -TaskName demosat-backup).LastTaskResult -eq 0 }
    $before = (& $exe pilot check --store $store)[0]

    $tasks = Get-ScheduledTask -TaskPath $folder -TaskName demosat-watch, demosat-listen
    $tasks | Disable-ScheduledTask | Out-Null; $tasks | Stop-ScheduledTask
    Wait-Until 'stopping the tasks stops the programs' { (Get-Job watch).Count + (Get-Job listen).Count -eq 0 } 30
    Move-Item $store "$store.broken"
    & $exe pilot restore (Get-ChildItem "$root\backups\*.zip").FullName --store $store
    Assert 'restored' ($LASTEXITCODE -eq 0)
    $tasks | Enable-ScheduledTask | Out-Null; $tasks | Start-ScheduledTask
    Wait-Until 'live mode goes on from the restored store' { Test-Page }
    Wait-Until 'with a round of its own' { (& $exe pilot status --store $store) -match 'state|running' }
    Assert "same data: $before" ((& $exe pilot check --store $store)[0] -eq $before)

    # an update, as docs/OPERATIONS.md says it: only the name (and here the Python)
    & powershell -NoProfile -ExecutionPolicy Bypass -File "$repo\deploy\windows\install.ps1" -Name demosat -Python $python
    Assert 'updated' ($LASTEXITCODE -eq 0)
    Wait-Until 'an update keeps the token, the data and the port' { Test-Page }
    Assert 'and the other settings' ((Get-ScheduledTask -TaskPath $folder -TaskName demosat-watch).Actions[0].Arguments -like '*-Interval 5')
    Assert 'and makes a backup first' (@(Get-ChildItem "$root\backups\*.zip").Count -eq 2)

    $cert, $key = "$root\config\server.pem", "$root\config\server.key"
    & $python -m pip install --quiet cryptography
    Push-Location $repo; & $python -m tests.certs "$env:TEMP\certs" | Out-Null; Pop-Location
    Copy-Item "$env:TEMP\certs\server.pem", "$env:TEMP\certs\server.key" "$root\config\"
    Add-Content "$root\config\demosat.env" -Encoding ASCII -Value "CHRONOSCOPE_TLS_CERT=$cert", "CHRONOSCOPE_TLS_KEY=$key"
    $listen = Get-ScheduledTask -TaskPath $folder -TaskName demosat-listen
    $listen | Stop-ScheduledTask; $listen | Start-ScheduledTask
    $ask = "import ssl, sys, urllib.request as u; r = u.Request('https://localhost:18787/health', headers={'Authorization': 'Bearer ' + sys.argv[1]}); " +
        "sys.exit(u.urlopen(r, context=ssl.create_default_context(cafile=sys.argv[2])).status != 200)"
    Wait-Until 'the web page answers over https' { & $python -c $ask $token "$env:TEMP\certs\ca.pem" 2>$null; $LASTEXITCODE -eq 0 }

    & powershell -NoProfile -ExecutionPolicy Bypass -File "$repo\deploy\windows\uninstall.ps1" -Name demosat
    Assert 'removed, data kept' (-not (Get-ScheduledTask -TaskPath $folder -ErrorAction SilentlyContinue) -and (Test-Path "$store\meta.json"))
}
catch {
    Write-Host "FAILED: $_ $($_.ScriptStackTrace)"
    Get-ChildItem "$root\logs" -ErrorAction SilentlyContinue | ForEach-Object { "--- $($_.Name)"; Get-Content $_.FullName -Tail 30 }
    Get-ScheduledTask -TaskPath $folder -ErrorAction SilentlyContinue | Get-ScheduledTaskInfo | Format-List TaskName, LastRunTime, LastTaskResult
    exit 1
}
