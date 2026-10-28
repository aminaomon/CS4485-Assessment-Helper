param([switch]$CheckOnly)

$ErrorActionPreference = 'Stop'
$demoRepo = Split-Path -Parent $PSScriptRoot
$demoPython = Join-Path $demoRepo '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $demoPython)) { throw 'Create the local .venv using VENV_SETUP.md first.' }

# Capture the existing local credential. Never echo it or save a second copy.
$demoReadCode = @'
import os
import sys
from dotenv import dotenv_values
key = "ASSESSMENT_DEMO_PASSWORD"
print(os.environ.get(key) or dotenv_values(sys.argv[1]).get(key) or "")
'@
$demoPassword = $demoReadCode | & $demoPython - (Join-Path $demoRepo '.env')
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($demoPassword)) {
    throw 'ASSESSMENT_DEMO_PASSWORD is missing from the local .env. Follow the README demo setup.'
}
try {
    if ($CheckOnly) {
        Write-Host 'The existing local demo password is configured. Its value was not displayed or copied.'
    } else {
        Set-Clipboard -Value $demoPassword
        Write-Host 'Demo password copied. Paste it into the local Assessment Helper sign-in page.'
        Write-Host 'Usernames: demo.faculty, demo.faculty2, demo.unlinked, demo.committee.'
    }
} finally { $demoPassword = $null }
