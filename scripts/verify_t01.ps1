param([string]$DataRoot = "C:\Higgs_clone_data", [string]$CondaEnv = "Higgs")
$ErrorActionPreference = "Stop"
Write-Host "=== T0.1 Smoke Check ==="

foreach ($sub in @("", "comfyui", "models", "db", "media", "temp")) {
    $dir = if ($sub) { Join-Path $DataRoot $sub } else { $DataRoot }
    if (-not (Test-Path -Path $dir -PathType Container)) { Write-Error "Missing required directory: $dir"; exit 1 }
    Write-Host "[OK] Directory exists: $dir"
}

$condaHook = Join-Path (conda info --base).Trim() "shell\condabin\conda-hook.ps1"
if (-not (Test-Path $condaHook)) { Write-Error "Conda hook not found at $condaHook"; exit 1 }
& $condaHook
conda activate $CondaEnv
if ($LASTEXITCODE -ne 0) { Write-Error "Failed to activate Conda environment '$CondaEnv'"; exit 1 }
Write-Host "[OK] Activated Conda environment: $CondaEnv"

$pyVer = python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ($LASTEXITCODE -ne 0 -or ($pyVer -notin @("3.11", "3.12"))) {
    Write-Error "Expected Python 3.11 or 3.12 in '$CondaEnv', got '$pyVer'"; exit 1
}
Write-Host "[OK] Python version: $pyVer ($(python -c 'import sys; print(sys.executable)'))"

foreach ($bin in @("ffmpeg", "ffprobe")) {
    $out = & $bin -version | Select-Object -First 1
    if ($LASTEXITCODE -ne 0) { Write-Error "$bin check failed"; exit 1 }
    Write-Host "[OK] $out"
}

Write-Host "=== T0.1 Smoke Check PASSED ==="
exit 0
