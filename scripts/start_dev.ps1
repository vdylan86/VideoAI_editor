param(
    [string]$DataRoot = "",
    [string]$CondaEnv = "Higgs",
    [string]$HostAddr = "127.0.0.1",
    [int]$ComfyPort = 8188,
    [int]$ApiPort = 8000,
    [int]$WebPort = 3000,
    [int]$StartupTimeoutSec = 120,
    [switch]$SkipComfy,
    [switch]$ProdWeb,
    [switch]$Detached,
    [switch]$Stop
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
$apiDir = Join-Path $repoRoot "apps\api"
$webDir = Join-Path $repoRoot "apps\web"
$logDir = Join-Path $env:TEMP "higgs_clone_dev"
$pidFile = Join-Path $logDir "pids.json"

function Stop-ProcessTree {
    param([int]$ProcessId)
    if ($ProcessId -le 0) { return }
    try {
        $null = Get-Process -Id $ProcessId -ErrorAction Stop
        & taskkill /PID $ProcessId /T /F | Out-Null
    }
    catch {
        # Already exited
    }
}

if ($Stop) {
    if (-not (Test-Path $pidFile)) {
        Write-Host "No running detached Higgs_clone dev services recorded at $pidFile."
        exit 0
    }
    $saved = Get-Content $pidFile -Raw | ConvertFrom-Json
    foreach ($entry in $saved.services) {
        if ($entry.pid) {
            Write-Host "Stopping $($entry.name) (PID $($entry.pid))..."
            Stop-ProcessTree -ProcessId ([int]$entry.pid)
        }
    }
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
    Write-Host "Stopped detached Higgs_clone services."
    exit 0
}

function Read-DotEnvValue {
    param([string]$EnvPath, [string]$Key)
    if (-not (Test-Path $EnvPath)) { return "" }
    foreach ($rawLine in (Get-Content $EnvPath)) {
        $line = $rawLine.Trim()
        if (-not $line -or $line.StartsWith("#") -or -not $line.Contains("=")) { continue }
        $parts = $line.Split("=", 2)
        if ($parts[0].Trim() -eq $Key) {
            return $parts[1].Trim().Trim('"').Trim("'")
        }
    }
    return ""
}

$dotEnvPath = Join-Path $repoRoot ".env"
if (-not $DataRoot) {
    if ($env:DATA_ROOT) {
        $DataRoot = $env:DATA_ROOT
    }
    else {
        $fromEnvFile = Read-DotEnvValue -EnvPath $dotEnvPath -Key "DATA_ROOT"
        $DataRoot = if ($fromEnvFile) { $fromEnvFile } else { "C:\Higgs_clone_data" }
    }
}

function Resolve-CondaPython {
    param([string]$EnvName)
    $candidates = New-Object System.Collections.Generic.List[string]
    try {
        $condaCmd = Get-Command conda -ErrorAction SilentlyContinue
        if ($condaCmd) {
            $condaBase = (& conda info --base 2>$null | Select-Object -First 1).Trim()
            if ($condaBase) {
                $candidates.Add((Join-Path $condaBase "envs\$EnvName\python.exe"))
            }
        }
    }
    catch {
        # Fallback to standard user paths below
    }
    $candidates.Add((Join-Path $env:USERPROFILE "anaconda3\envs\$EnvName\python.exe"))
    $candidates.Add((Join-Path $env:USERPROFILE "miniconda3\envs\$EnvName\python.exe"))
    $candidates.Add("C:\ProgramData\anaconda3\envs\$EnvName\python.exe")

    foreach ($cand in $candidates) {
        if ($cand -and (Test-Path $cand)) {
            return $cand
        }
    }
    throw "Python executable for Conda env '$EnvName' not found. Checked: $($candidates -join ', ')"
}

function Wait-EndpointReady {
    param(
        [string]$Name,
        [string]$Url,
        [System.Diagnostics.Process]$Process,
        [string]$StderrLog,
        [int]$TimeoutSec,
        [scriptblock]$BodyValidator = $null
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        if ($Process -and $Process.HasExited) {
            $tail = ""
            if ($StderrLog -and (Test-Path $StderrLog)) {
                $tail = (Get-Content $StderrLog -Tail 30 -ErrorAction SilentlyContinue) -join "`n"
            }
            throw "$Name exited prematurely with code $($Process.ExitCode).`n$tail"
        }
        try {
            $resp = Invoke-WebRequest -Uri $Url -TimeoutSec 2 -UseBasicParsing
            if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 300) {
                if ($null -eq $BodyValidator -or (& $BodyValidator $resp.Content)) {
                    return $resp.Content
                }
            }
        }
        catch {
            Start-Sleep -Milliseconds 400
            continue
        }
        Start-Sleep -Milliseconds 400
    }
    throw "$Name did not become healthy at $Url within ${TimeoutSec}s."
}

$pythonExe = Resolve-CondaPython -EnvName $CondaEnv
$condaEnvDir = Split-Path -Parent $pythonExe
$condaLibBin = Join-Path $condaEnvDir "Library\bin"
$condaScripts = Join-Path $condaEnvDir "Scripts"

$nodeCmd = Get-Command node -ErrorAction SilentlyContinue
if (-not $nodeCmd) {
    throw "Node.js ('node') was not found on PATH."
}
$nodeExe = $nodeCmd.Source
$nextBin = Join-Path $webDir "node_modules\next\dist\bin\next"
if (-not (Test-Path $nextBin)) {
    throw "Next.js binary not found at $nextBin. Run 'npm install' in $webDir first."
}

$comfyDir = Join-Path $DataRoot "comfyui"
$comfyMain = Join-Path $comfyDir "main.py"
$modelsDir = Join-Path $DataRoot "models"
if (-not $SkipComfy -and -not (Test-Path $comfyMain)) {
    throw "ComfyUI main.py not found at $comfyMain"
}

if (-not (Test-Path $apiDir)) { throw "FastAPI directory not found at $apiDir" }
if (-not (Test-Path $webDir)) { throw "Next.js directory not found at $webDir" }

New-Item -ItemType Directory -Path $logDir -Force | Out-Null

$env:DATA_ROOT = $DataRoot
$env:COMFYUI_URL = "http://$HostAddr`:$ComfyPort"
$env:API_PORT = "$ApiPort"
$env:NEXT_PUBLIC_API_URL = "http://$HostAddr`:$ApiPort"
$env:PYTHONUNBUFFERED = "1"
$env:HF_HOME = Join-Path $env:TEMP "higgs_clone_hf_cache"
$env:PATH = "$condaEnvDir;$condaLibBin;$condaScripts;$env:PATH"

$started = New-Object System.Collections.Generic.List[object]

try {
    if (-not $SkipComfy) {
        $comfyOut = Join-Path $logDir "comfyui.stdout.log"
        $comfyErr = Join-Path $logDir "comfyui.stderr.log"
        Write-Host "[1/3] Starting ComfyUI at http://$HostAddr`:$ComfyPort..."
        $comfyProc = Start-Process -FilePath $pythonExe `
            -ArgumentList @("main.py", "--use-pytorch-cross-attention", "--listen", $HostAddr, "--port", "$ComfyPort", "--models-directory", $modelsDir) `
            -WorkingDirectory $comfyDir `
            -RedirectStandardOutput $comfyOut `
            -RedirectStandardError $comfyErr `
            -WindowStyle Hidden `
            -PassThru
        $started.Add([pscustomobject]@{ name = "comfyui"; proc = $comfyProc; pid = $comfyProc.Id; log = $comfyErr })
        $null = Wait-EndpointReady -Name "ComfyUI" -Url "http://$HostAddr`:$ComfyPort/system_stats" -Process $comfyProc -StderrLog $comfyErr -TimeoutSec $StartupTimeoutSec
        Write-Host "      ComfyUI healthy."
    }
    else {
        Write-Host "[1/3] Skipping ComfyUI launch (-SkipComfy)."
    }

    $apiOut = Join-Path $logDir "api.stdout.log"
    $apiErr = Join-Path $logDir "api.stderr.log"
    Write-Host "[2/3] Starting FastAPI at http://$HostAddr`:$ApiPort..."
    $apiProc = Start-Process -FilePath $pythonExe `
        -ArgumentList @("-m", "uvicorn", "app.main:app", "--host", $HostAddr, "--port", "$ApiPort") `
        -WorkingDirectory $apiDir `
        -RedirectStandardOutput $apiOut `
        -RedirectStandardError $apiErr `
        -WindowStyle Hidden `
        -PassThru
    $started.Add([pscustomobject]@{ name = "fastapi"; proc = $apiProc; pid = $apiProc.Id; log = $apiErr })
    $expectComfy = -not $SkipComfy
    $apiHealthRaw = Wait-EndpointReady -Name "FastAPI" -Url "http://$HostAddr`:$ApiPort/health" -Process $apiProc -StderrLog $apiErr -TimeoutSec $StartupTimeoutSec -BodyValidator {
        param($body)
        try {
            $parsed = $body | ConvertFrom-Json
            if (-not $parsed.sqlite -or -not $parsed.ffmpeg) { return $false }
            if ($expectComfy -and -not $parsed.comfyui) { return $false }
            return $true
        }
        catch {
            return $false
        }
    }
    Write-Host "      FastAPI healthy: $apiHealthRaw"

    $webMode = if ($ProdWeb) { "start" } else { "dev" }
    $webOut = Join-Path $logDir "web.stdout.log"
    $webErr = Join-Path $logDir "web.stderr.log"
    Write-Host "[3/3] Starting Next.js ($webMode) at http://$HostAddr`:$WebPort..."
    $webProc = Start-Process -FilePath $nodeExe `
        -ArgumentList @($nextBin, $webMode, "-H", $HostAddr, "-p", "$WebPort") `
        -WorkingDirectory $webDir `
        -RedirectStandardOutput $webOut `
        -RedirectStandardError $webErr `
        -WindowStyle Hidden `
        -PassThru
    $started.Add([pscustomobject]@{ name = "nextjs"; proc = $webProc; pid = $webProc.Id; log = $webErr })
    $null = Wait-EndpointReady -Name "Next.js" -Url "http://$HostAddr`:$WebPort/" -Process $webProc -StderrLog $webErr -TimeoutSec $StartupTimeoutSec
    Write-Host "      Next.js healthy."

    Write-Host ""
    Write-Host "=== Higgs_clone Studio Ready ==="
    Write-Host "  Web UI : http://$HostAddr`:$WebPort"
    Write-Host "  API    : http://$HostAddr`:$ApiPort/health"
    if (-not $SkipComfy) {
        Write-Host "  ComfyUI: http://$HostAddr`:$ComfyPort/system_stats"
    }
    Write-Host "  Logs   : $logDir"

    if ($Detached) {
        $manifest = @{
            started_at = (Get-Date).ToString("o")
            data_root = $DataRoot
            services = @($started | ForEach-Object { @{ name = $_.name; pid = $_.pid } })
        }
        $manifest | ConvertTo-Json -Depth 4 | Set-Content -Path $pidFile -Encoding UTF8
        Write-Host "Detached PIDs saved to $pidFile. Run '.\scripts\start_dev.ps1 -Stop' to stop all services."
        exit 0
    }

    Write-Host "Press Ctrl+C to stop all services..."
    while ($true) {
        foreach ($svc in $started) {
            if ($svc.proc.HasExited) {
                throw "Service '$($svc.name)' (PID $($svc.pid)) exited unexpectedly with code $($svc.proc.ExitCode)."
            }
        }
        Start-Sleep -Seconds 1
    }
}
catch {
    foreach ($svc in $started) {
        Stop-ProcessTree -ProcessId $svc.pid
    }
    throw
}
finally {
    if (-not $Detached) {
        foreach ($svc in $started) {
            Stop-ProcessTree -ProcessId $svc.pid
        }
    }
}
