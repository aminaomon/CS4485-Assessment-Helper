param([switch]$Interactive)

$ErrorActionPreference = 'Stop'
$demoRepo = Split-Path -Parent $PSScriptRoot
$demoPython = Join-Path $demoRepo '.venv\Scripts\python.exe'
$demoPsql = Join-Path $demoRepo '.venv\runtime\pgsql\bin'
$demoOldPath = $env:PATH
$demoOldOptions = $env:PGOPTIONS
try {
    if (Test-Path -LiteralPath (Join-Path $demoPsql 'psql.exe')) { $env:PATH = $demoPsql + ';' + $env:PATH }
    if (-not (Get-Command psql -ErrorAction SilentlyContinue)) { throw 'Install the PostgreSQL psql client or use the bundled local demo runtime.' }
    $env:PGOPTIONS = ($demoOldOptions + ' -c default_transaction_read_only=on').Trim()
    Push-Location -LiteralPath $demoRepo
    try {
        Write-Host 'Assessment Helper PostgreSQL backend. This connection defaults to read-only transactions.'
        if ($Interactive) {
            Write-Host 'Use \dt for tables, \d teaching_assignment for its schema, and \q to exit.'
            & $demoPython manage.py dbshell -- -X -P pager=off -v ON_ERROR_STOP=1
        } else {
            & $demoPython manage.py dbshell -- -X -v ON_ERROR_STOP=1 -f (Join-Path $PSScriptRoot 'faculty_backend.sql')
        }
        if ($LASTEXITCODE -ne 0) { throw 'The SQL demo failed. Start the Faculty demo first, then review the database setup.' }
    } finally { Pop-Location }
} finally {
    $env:PATH = $demoOldPath
    if ($null -eq $demoOldOptions) { Remove-Item Env:PGOPTIONS -ErrorAction SilentlyContinue } else { $env:PGOPTIONS = $demoOldOptions }
}
