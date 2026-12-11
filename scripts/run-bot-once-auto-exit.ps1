# run-bot-once-auto-exit.ps1
param(
    [int]$FastScanThresholdSec = 10,
    [int]$HoldAfterFastScanSec = 30
)

$ErrorActionPreference = "Stop"

$ProjectDir = "C:\Users\srana\bingx_smc_bot"
$VenvPython = Join-Path $ProjectDir "venv\Scripts\python.exe"
$DotVenvPython = Join-Path $ProjectDir ".venv\Scripts\python.exe"
$MainScript = Join-Path $ProjectDir "main.py"

if (Test-Path $VenvPython) {
    $PythonExe = $VenvPython
} elseif (Test-Path $DotVenvPython) {
    $PythonExe = $DotVenvPython
} else {
    Write-Error "Virtual environment python.exe not found in $ProjectDir (expected venv\Scripts\python.exe)."
    exit 1
}

Set-Location $ProjectDir
$sw = [System.Diagnostics.Stopwatch]::StartNew()

Write-Host "[INFO] Running single SMC scan (--once)..." -ForegroundColor Cyan
& $PythonExe $MainScript --once
$exitCode = $LASTEXITCODE
$sw.Stop()

$elapsedSec = [math]::Round($sw.Elapsed.TotalSeconds, 2)
Write-Host "[INFO] Scan finished in $elapsedSec sec (exit code: $exitCode)." -ForegroundColor Cyan

if ($exitCode -eq 0 -and $elapsedSec -lt $FastScanThresholdSec) {
    Write-Host "[INFO] Scan took less than ${FastScanThresholdSec}s. Keeping window open for ${HoldAfterFastScanSec}s before auto-exit..." -ForegroundColor Yellow
    Start-Sleep -Seconds $HoldAfterFastScanSec
    Write-Host "[INFO] Auto-exiting script." -ForegroundColor Cyan
    exit 0
}

exit $exitCode