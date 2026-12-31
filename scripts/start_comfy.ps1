param(
    [string]$DataRoot = "C:\Higgs_clone_data",
    [string]$CondaEnv = "Higgs",
    [string]$HostAddr = "127.0.0.1",
    [int]$Port = 8188
)

$ErrorActionPreference = "Stop"

$comfyDir = Join-Path $DataRoot "comfyui"
$mainPy = Join-Path $comfyDir "main.py"
if (-not (Test-Path $mainPy)) {
    throw "ComfyUI main.py not found at $mainPy"
}

$condaBase = (conda info --base).Trim()
$pythonExe = Join-Path $condaBase "envs\$CondaEnv\python.exe"
if (-not (Test-Path $pythonExe)) {
    throw "Python executable for Conda env '$CondaEnv' not found at $pythonExe"
}

$modelsDir = Join-Path $DataRoot "models"
$env:HF_HOME = Join-Path $DataRoot "temp\hf_cache"
$env:PYTHONUNBUFFERED = "1"

Push-Location $comfyDir
try {
    Write-Host "Starting ComfyUI at http://$HostAddr`:$Port using $pythonExe..."
    & $pythonExe main.py --use-pytorch-cross-attention --listen $HostAddr --port $Port --models-directory $modelsDir
}
finally {
    Pop-Location
}
