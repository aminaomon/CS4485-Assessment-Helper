param([switch]$NoBrowser, [int]$WebPort = 8768)

$ErrorActionPreference = 'Stop'
$taskRepo = Split-Path -Parent $PSScriptRoot
$taskPython = Join-Path $taskRepo '.venv\Scripts\python.exe'
$taskRuntime = Join-Path $taskRepo '.venv\runtime'
$taskDemoUrl = "http://127.0.0.1:$WebPort/dashboard/faculty/"
$taskManifest = Join-Path $taskRuntime "faculty-demo-$WebPort.json"
$taskManage = Join-Path $taskRepo 'manage.py'

function Get-TaskListener {
    Get-NetTCPConnection -LocalPort $WebPort -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
}

function Get-TaskFileHash([string]$Path) {
    $taskStream = [System.IO.File]::OpenRead($Path)
    $taskFileHasher = [System.Security.Cryptography.SHA256]::Create()
    try {
        ([BitConverter]::ToString($taskFileHasher.ComputeHash($taskStream))).Replace('-', '')
    } finally {
        $taskFileHasher.Dispose()
        $taskStream.Dispose()
    }
}

function Get-TaskFingerprint {
    $taskParts = foreach ($taskFolder in @('accounts', 'config', 'courses', 'evaluations', 'faculty', 'observations')) {
        Get-ChildItem -LiteralPath (Join-Path $taskRepo $taskFolder) -Recurse -File |
            Where-Object { $_.Extension -in @('.py', '.html', '.css', '.svg') } |
            Sort-Object FullName | ForEach-Object { $_.FullName + ':' + (Get-TaskFileHash $_.FullName) }
    }
    foreach ($taskConfigFile in @('.env', 'requirements.txt')) {
        $taskConfigPath = Join-Path $taskRepo $taskConfigFile
        if (Test-Path -LiteralPath $taskConfigPath) { $taskParts += Get-TaskFileHash $taskConfigPath }
    }
    $taskParts += Get-ChildItem Env: | Where-Object { $_.Name -match '^(DJANGO_|POSTGRES_|NEBULA_|ASSESSMENT_)' } |
        Sort-Object Name | ForEach-Object { $_.Name + '=' + $_.Value }
    $taskHasher = [System.Security.Cryptography.SHA256]::Create()
    try {
        [BitConverter]::ToString($taskHasher.ComputeHash([System.Text.Encoding]::UTF8.GetBytes(($taskParts -join "`n"))))
    } finally { $taskHasher.Dispose() }
}

function Test-TaskPort([int]$Port) {
    $taskSocket = [System.Net.Sockets.TcpClient]::new()
    try {
        $taskConnect = $taskSocket.BeginConnect('127.0.0.1', $Port, $null, $null)
        if (-not $taskConnect.AsyncWaitHandle.WaitOne(800)) { return $false }
        $taskSocket.EndConnect($taskConnect)
        return $true
    } catch { return $false } finally { $taskSocket.Dispose() }
}

Set-Location -LiteralPath $taskRepo
if (-not (Test-Path -LiteralPath $taskPython)) { throw 'Create the project .venv first using VENV_SETUP.md.' }
New-Item -ItemType Directory -Path $taskRuntime -Force | Out-Null
$taskConnection = & $taskPython -c "import os; from dotenv import load_dotenv; load_dotenv(); import json; print(json.dumps({'host':os.getenv('POSTGRES_HOST','localhost'),'port':int(os.getenv('POSTGRES_PORT','5432'))}))"
if ($LASTEXITCODE -ne 0) { throw 'Could not read the local database host and port.' }
$taskConnection = $taskConnection | ConvertFrom-Json

if ($taskConnection.host -in @('127.0.0.1', 'localhost') -and -not (Test-TaskPort $taskConnection.port)) {
    $taskPgCtl = Join-Path $taskRuntime 'pgsql\bin\pg_ctl.exe'
    $taskPgData = Join-Path $taskRuntime 'data'
    if (-not (Test-Path -LiteralPath $taskPgCtl) -or -not (Test-Path -LiteralPath $taskPgData)) {
        throw 'Start your configured PostgreSQL service, then run this launcher again.'
    }
    & $taskPgCtl -D $taskPgData -l (Join-Path $taskRuntime 'postgres.log') -o "-h 127.0.0.1 -p $($taskConnection.port)" -w start
    if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL could not start.' }
}

& $taskPython manage.py migrate --check
if ($LASTEXITCODE -ne 0) { throw 'Run python manage.py migrate before presenting.' }
Write-Host 'Checking the reviewed teaching import in a separate temporary test database.'
& $taskPython manage.py test courses.test_reviewed_teaching_import --noinput
if ($LASTEXITCODE -ne 0) { throw 'The reviewed teaching-import checks failed.' }
& $taskPython scripts/demo_faculty_management.py
if ($LASTEXITCODE -ne 0) { throw 'The Faculty demo checks failed. Review the message above.' }

$taskFingerprint = Get-TaskFingerprint
$taskListener = Get-TaskListener
if ($taskListener) {
    $taskOwner = Get-CimInstance Win32_Process -Filter "ProcessId=$($taskListener.OwningProcess)"
    $taskSaved = if (Test-Path -LiteralPath $taskManifest) { Get-Content -Raw -LiteralPath $taskManifest | ConvertFrom-Json } else { $null }
    if (-not $taskSaved -or $taskSaved.pid -ne $taskOwner.ProcessId -or
        [string]$taskSaved.createdTicks -ne [string]$taskOwner.CreationDate.ToUniversalTime().Ticks -or
        $taskSaved.repo -ne $taskRepo -or -not $taskOwner.CommandLine.Contains($taskManage)) {
        throw "Port $WebPort is already occupied by a process this launcher does not own. Stop the earlier demo in its terminal or choose -WebPort 8769."
    }
    if ($taskSaved.fingerprint -ne $taskFingerprint) {
        Stop-Process -Id $taskOwner.ProcessId
        for ($taskAttempt = 0; $taskAttempt -lt 20 -and (Get-TaskListener); $taskAttempt++) { Start-Sleep -Milliseconds 100 }
        if (Get-TaskListener) { throw 'The previous owned demo process has not stopped.' }
        $taskListener = $null
    }
}
if (-not $taskListener) {
    Start-Process -FilePath $taskPython -WorkingDirectory $taskRepo `
        -ArgumentList @(('"' + $taskManage + '"'), 'runserver', "127.0.0.1:$WebPort", '--noreload') `
        -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $taskRuntime 'faculty-demo-output.log') `
        -RedirectStandardError (Join-Path $taskRuntime 'faculty-demo-error.log') | Out-Null
}
$taskWebReady = $false
for ($taskAttempt = 0; $taskAttempt -lt 30; $taskAttempt++) {
    try {
        $taskResponse = Invoke-WebRequest -Uri "http://127.0.0.1:$WebPort/health/" -TimeoutSec 2 -UseBasicParsing
        if ($taskResponse.StatusCode -eq 200 -and ($taskResponse.Content | ConvertFrom-Json).status -eq 'ok') {
            $taskWebReady = $true
            break
        }
    } catch { }
    Start-Sleep -Milliseconds 250
}
if (-not $taskWebReady) { throw 'The web app is unavailable. Check .venv/runtime/faculty-demo-error.log.' }
$taskListener = Get-TaskListener
$taskOwner = Get-CimInstance Win32_Process -Filter "ProcessId=$($taskListener.OwningProcess)"
if (-not $taskOwner.CommandLine.Contains($taskManage)) { throw 'The running app does not match this checkout.' }
@{ pid = $taskOwner.ProcessId; createdTicks = [string]$taskOwner.CreationDate.ToUniversalTime().Ticks; repo = $taskRepo; fingerprint = $taskFingerprint } |
    ConvertTo-Json | Set-Content -LiteralPath $taskManifest -Encoding UTF8

Write-Host ''
Write-Host 'FACULTY MANAGEMENT BROWSER DEMO' -ForegroundColor Cyan
Write-Host $taskDemoUrl
Write-Host '1. demo.faculty: Home, Profile and teaching history, then Evaluation sign-up.'
Write-Host '2. Show current CS 3300 and historical CS 4400; only current sections appear in sign-up.'
Write-Host '3. demo.faculty2: shared section 003 is visible; Taylor''s private history is absent.'
Write-Host '4. demo.unlinked and demo.committee: show the protected Faculty route is denied.'
Write-Host '5. Show docs/WEEK7_FACULTY_MANAGEMENT.md for the schema and exact code locations.'
Write-Host 'Use ASSESSMENT_DEMO_PASSWORD from your ignored local .env. This launcher never prints it.'
Write-Host 'The terminal checks roll back their sessions. The browser uses normal local login sessions.'
if (-not $NoBrowser) { Start-Process $taskDemoUrl }
