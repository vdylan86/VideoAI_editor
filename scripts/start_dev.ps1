param([string]$DataRoot = "", [string]$CondaEnv = "Higgs", [string]$HostAddr = "127.0.0.1", [int]$ComfyPort = 8188, [int]$ApiPort = 8000, [int]$WebPort = 3000, [int]$StartupTimeoutSec = 120, [switch]$SkipComfy, [switch]$ProdWeb, [switch]$Detached, [switch]$Stop)
$ErrorActionPreference = "Stop"
$repoRoot = Split-Path -Parent $PSScriptRoot
$apiDir, $webDir, $logDir = (Join-Path $repoRoot "apps\api"), (Join-Path $repoRoot "apps\web"), (Join-Path $env:TEMP "higgs_clone_dev")
$pidFile = Join-Path $logDir "pids.json"

function Stop-ProcessTree([int]$ProcessId) {
    if ($ProcessId -le 0) { return }
    try { $null = Get-Process -Id $ProcessId -ErrorAction Stop; & taskkill /PID $ProcessId /T /F | Out-Null } catch {}
}

if ($Stop) {
    if (-not (Test-Path $pidFile)) { Write-Host "No running detached Higgs_clone dev services recorded at $pidFile."; exit 0 }
    foreach ($e in (Get-Content $pidFile -Raw | ConvertFrom-Json).services) {
        if ($e.pid) { Write-Host "Stopping $($e.name) (PID $($e.pid))..."; Stop-ProcessTree ([int]$e.pid) }
    }
    Remove-Item $pidFile -Force -ErrorAction SilentlyContinue
    Write-Host "Stopped detached Higgs_clone services."; exit 0
}

function Resolve-DataRoot([string]$Arg, [string]$EnvPath) {
    if ($Arg) { return $Arg }
    if ($env:DATA_ROOT) { return $env:DATA_ROOT }
    if (Test-Path $EnvPath) {
        foreach ($raw in (Get-Content $EnvPath)) {
            $line = $raw.Trim()
            if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
                $k, $v = $line.Split("=", 2)
                if ($k.Trim() -eq "DATA_ROOT" -and ($val = $v.Trim().Trim('"').Trim("'"))) { return $val }
            }
        }
    }
    return "C:\Higgs_clone_data"
}

function Resolve-CondaPython([string]$EnvName) {
    $cands = [System.Collections.Generic.List[string]]::new()
    try { if (Get-Command conda -ErrorAction SilentlyContinue) { if ($b = (& conda info --base 2>$null | Select-Object -First 1).Trim()) { $cands.Add((Join-Path $b "envs\$EnvName\python.exe")) } } } catch {}
    foreach ($p in @("$env:USERPROFILE\anaconda3", "$env:USERPROFILE\miniconda3", "C:\ProgramData\anaconda3")) { $cands.Add((Join-Path $p "envs\$EnvName\python.exe")) }
    foreach ($c in $cands) { if ($c -and (Test-Path $c)) { return $c } }
    throw "Python executable for Conda env '$EnvName' not found. Checked: $($cands -join ', ')"
}

function Start-ManagedService([string]$Step, [string]$Name, [string]$FilePath, [string[]]$ArgList, [string]$WorkDir, [string]$Url, [scriptblock]$Validator = $null) {
    $outLog, $errLog = (Join-Path $logDir "$Name.stdout.log"), (Join-Path $logDir "$Name.stderr.log")
    Write-Host "$Step Starting $Name at $Url..."
    $proc = Start-Process -FilePath $FilePath -ArgumentList $ArgList -WorkingDirectory $WorkDir -RedirectStandardOutput $outLog -RedirectStandardError $errLog -WindowStyle Hidden -PassThru
    $started.Add([pscustomobject]@{ name = $Name; proc = $proc; pid = $proc.Id; log = $errLog })
    $deadline = (Get-Date).AddSeconds($StartupTimeoutSec)
    while ((Get-Date) -lt $deadline) {
        if ($proc.HasExited) {
            $tail = if (Test-Path $errLog) { (Get-Content $errLog -Tail 30 -ErrorAction SilentlyContinue) -join "`n" } else { "" }
            throw "$Name exited prematurely with code $($proc.ExitCode).`n$tail"
        }
        try {
            $resp = Invoke-WebRequest -Uri $Url -TimeoutSec 2 -UseBasicParsing
            if ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 300 -and ($null -eq $Validator -or (& $Validator $resp.Content))) { return $resp.Content }
        } catch {}
        Start-Sleep -Milliseconds 400
    }
    throw "$Name did not become healthy at $Url within ${StartupTimeoutSec}s."
}

$DataRoot = Resolve-DataRoot -Arg $DataRoot -EnvPath (Join-Path $repoRoot ".env")
$pythonExe = Resolve-CondaPython -EnvName $CondaEnv
$condaEnvDir = Split-Path -Parent $pythonExe
$nodeCmd = Get-Command node -ErrorAction SilentlyContinue
if (-not $nodeCmd) { throw "Node.js ('node') was not found on PATH." }
$nextBin = Join-Path $webDir "node_modules\next\dist\bin\next"
if (-not (Test-Path $nextBin)) { throw "Next.js binary not found at $nextBin. Run 'npm install' in $webDir first." }
$comfyDir, $modelsDir = (Join-Path $DataRoot "comfyui"), (Join-Path $DataRoot "models")
if (-not $SkipComfy -and -not (Test-Path (Join-Path $comfyDir "main.py"))) { throw "ComfyUI main.py not found in $comfyDir" }
foreach ($d in @($apiDir, $webDir)) { if (-not (Test-Path $d)) { throw "Directory not found: $d" } }

New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$env:DATA_ROOT, $env:COMFYUI_URL, $env:API_PORT = $DataRoot, "http://$HostAddr`:$ComfyPort", "$ApiPort"
$env:NEXT_PUBLIC_API_URL, $env:PYTHONUNBUFFERED, $env:HF_HOME = "http://$HostAddr`:$ApiPort", "1", (Join-Path $env:TEMP "higgs_clone_hf_cache")
$env:PATH = "$condaEnvDir;$(Join-Path $condaEnvDir 'Library\bin');$(Join-Path $condaEnvDir 'Scripts');$env:PATH"

$started = [System.Collections.Generic.List[object]]::new()
try {
    if (-not $SkipComfy) {
        $null = Start-ManagedService "[1/3]" "comfyui" $pythonExe @("main.py", "--use-pytorch-cross-attention", "--listen", $HostAddr, "--port", "$ComfyPort", "--models-directory", $modelsDir) $comfyDir "http://$HostAddr`:$ComfyPort/system_stats"
        Write-Host "      ComfyUI healthy."
    } else { Write-Host "[1/3] Skipping ComfyUI launch (-SkipComfy)." }

    $expectComfy = -not $SkipComfy
    $apiHealthRaw = Start-ManagedService "[2/3]" "fastapi" $pythonExe @("-m", "uvicorn", "app.main:app", "--host", $HostAddr, "--port", "$ApiPort") $apiDir "http://$HostAddr`:$ApiPort/health" {
        param($body)
        try { $p = $body | ConvertFrom-Json; [bool]($p.sqlite -and $p.ffmpeg -and (-not $expectComfy -or $p.comfyui)) } catch { $false }
    }
    Write-Host "      FastAPI healthy: $apiHealthRaw"

    $webMode = if ($ProdWeb) { "start" } else { "dev" }
    $null = Start-ManagedService "[3/3]" "nextjs" $nodeCmd.Source @($nextBin, $webMode, "-H", $HostAddr, "-p", "$WebPort") $webDir "http://$HostAddr`:$WebPort/"
    Write-Host "      Next.js healthy.`n`n=== Higgs_clone Studio Ready ===`n  Web UI : http://$HostAddr`:$WebPort`n  API    : http://$HostAddr`:$ApiPort/health"
    if (-not $SkipComfy) { Write-Host "  ComfyUI: http://$HostAddr`:$ComfyPort/system_stats" }
    Write-Host "  Logs   : $logDir"

    if ($Detached) {
        @{ started_at = (Get-Date).ToString("o"); data_root = $DataRoot; services = @($started | ForEach-Object { @{ name = $_.name; pid = $_.pid } }) } | ConvertTo-Json -Depth 4 | Set-Content -Path $pidFile -Encoding UTF8
        Write-Host "Detached PIDs saved to $pidFile. Run '.\scripts\start_dev.ps1 -Stop' to stop all services."; exit 0
    }
    Write-Host "Press Ctrl+C to stop all services..."
    while ($true) {
        foreach ($svc in $started) { if ($svc.proc.HasExited) { throw "Service '$($svc.name)' (PID $($svc.pid)) exited with code $($svc.proc.ExitCode)." } }
        Start-Sleep -Seconds 1
    }
} catch { foreach ($svc in $started) { Stop-ProcessTree $svc.pid }; throw }
finally { if (-not $Detached) { foreach ($svc in $started) { Stop-ProcessTree $svc.pid } } }
