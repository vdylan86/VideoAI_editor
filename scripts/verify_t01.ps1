param(
    [string]$DataRoot = "C:\Higgs_clone_data",
    [string]$CondaEnv = "Higgs"
)

$ErrorActionPreference = "Stop"

Write-Host "=== T0.1 Smoke Check ==="

# 1. Verify DATA_ROOT and required subdirectories
$requiredDirs = @(
    $DataRoot,
    (Join-Path $DataRoot "comfyui"),
    (Join-Path $DataRoot "models"),
    (Join-Path $DataRoot "db"),
    (Join-Path $DataRoot "media"),
    (Join-Path $DataRoot "temp")
)

foreach ($dir in $requiredDirs) {
    if (-not (Test-Path -Path $dir -PathType Container)) {
        Write-Error "Missing required directory: $dir"
        exit 1
    }
    Write-Host "[OK] Directory exists: $dir"
}

# 2. Verify Conda environment activation and Python version (3.11 or 3.12)
$condaBase = (conda info --base).Trim()
$condaHook = Join-Path $condaBase "shell\condabin\conda-hook.ps1"
if (-not (Test-Path $condaHook)) {
    Write-Error "Conda hook not found at $condaHook"
    exit 1
}

& $condaHook
conda activate $CondaEnv
if ($LASTEXITCODE -ne 0) {
    Write-Error "Failed to activate Conda environment '$CondaEnv'"
    exit 1
}
Write-Host "[OK] Activated Conda environment: $CondaEnv"

$pyVer = python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ($LASTEXITCODE -ne 0 -or ($pyVer -ne "3.11" -and $pyVer -ne "3.12")) {
    Write-Error "Expected Python 3.11 or 3.12 in '$CondaEnv', got '$pyVer'"
    exit 1
}
Write-Host "[OK] Python version: $pyVer ($(python -c 'import sys; print(sys.executable)'))"

# 3. Verify ffmpeg and ffprobe
$ffmpegOut = ffmpeg -version | Select-Object -First 1
if ($LASTEXITCODE -ne 0) {
    Write-Error "ffmpeg check failed"
    exit 1
}
Write-Host "[OK] $ffmpegOut"

$ffprobeOut = ffprobe -version | Select-Object -First 1
if ($LASTEXITCODE -ne 0) {
    Write-Error "ffprobe check failed"
    exit 1
}
Write-Host "[OK] $ffprobeOut"

Write-Host "=== T0.1 Smoke Check PASSED ==="
exit 0
