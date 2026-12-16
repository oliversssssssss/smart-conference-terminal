$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    if (-not (Test-Path '.venv/Scripts/python.exe')) {
        python -m venv .venv
        if ($LASTEXITCODE -ne 0) { throw 'Could not create .venv' }
    }
    $python = (Resolve-Path '.venv/Scripts/python.exe').Path
    & $python -m pip install -r requirements-conference.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
    & $python scripts/setup_yunet.py
    if ($LASTEXITCODE -ne 0) { throw 'YuNet download failed' }
    $env:PYTHONPATH = Join-Path $PWD 'python'
    if (-not (Test-Path 'models/speech_gate.json')) {
        & $python -m conference.vad
        if ($LASTEXITCODE -ne 0) { throw 'Speech gate training failed' }
    }
} finally {
    Pop-Location
}
