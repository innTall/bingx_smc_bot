$projectRoot = Split-Path -Parent $PSScriptRoot

Set-Location $projectRoot
Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned -Force
& (Join-Path $projectRoot "venv\Scripts\Activate.ps1")
python main.py