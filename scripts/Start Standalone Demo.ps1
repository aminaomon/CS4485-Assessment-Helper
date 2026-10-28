param([switch]$NoBrowser, [int]$WebPort = 8768)

$ErrorActionPreference = 'Stop'
$demoRepo = Split-Path -Parent $PSScriptRoot
$demoPython = Join-Path $demoRepo '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $demoPython)) { throw 'Create the local .venv using VENV_SETUP.md first.' }

# The Desktop and older OneDrive paths can identify the same Windows folder.
# Reuse the owned launcher's spelling only after verifying filesystem identity.
$demoManifest = Join-Path $demoRepo ".venv\runtime\faculty-demo-$WebPort.json"
if (Test-Path -LiteralPath $demoManifest) {
    $demoSaved = Get-Content -Raw -LiteralPath $demoManifest | ConvertFrom-Json
    if ($demoSaved.repo -and (Test-Path -LiteralPath $demoSaved.repo)) {
        $demoSameFolder = & $demoPython -c 'import os,sys; print(int(os.path.samefile(sys.argv[1],sys.argv[2])))' $demoRepo $demoSaved.repo
        if ($LASTEXITCODE -ne 0) { throw 'Could not verify the previous demo checkout.' }
        if ($demoSameFolder -eq '1') { $demoRepo = $demoSaved.repo }
    }
}
& (Join-Path $demoRepo 'scripts\Start Faculty Demo.ps1') -NoBrowser:$NoBrowser -WebPort $WebPort
