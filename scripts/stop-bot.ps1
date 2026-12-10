$projectRoot = Split-Path -Parent $PSScriptRoot
$projectFolderName = Split-Path -Leaf $projectRoot

$botProcesses = Get-CimInstance Win32_Process -Filter "Name = 'python.exe'" | Where-Object {
    $_.CommandLine -like "*main.py*" -and $_.CommandLine -like "*$projectFolderName*"
}

if ($botProcesses) {
    foreach ($proc in $botProcesses) {
        Stop-Process -Id $proc.ProcessId -Force
        Write-Host "[INFO] Bot stopped (PID: $($proc.ProcessId))" -ForegroundColor Green
    }
} else {
    Write-Host "[INFO] Running bot process not found." -ForegroundColor Yellow
}