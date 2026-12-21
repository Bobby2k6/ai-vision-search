# Installs the Python libraries for AI Vision Search into the embedded Python.
# Run by the installer after copying files, and again by start.ps1 if it did not finish.
# Needs internet. Takes about 4 minutes (about 10 more with the GPU option).

# "Continue": pip writes warnings to stderr, which must not stop the script. Failures are caught by exit codes.
$ErrorActionPreference = "Continue"
$root   = Split-Path -Parent $MyInvocation.MyCommand.Path
$py     = Join-Path $root "python\python.exe"
$appDir = Join-Path $root "app"
$done   = Join-Path $root "setup.done"
$useGpu = Test-Path (Join-Path $root "gpu.flag")
$host.UI.RawUI.WindowTitle = "AI Vision Search - setup"

Start-Transcript -Path (Join-Path $root "setup.log") -Append | Out-Null

function Invoke-Pip {
    param([string[]]$PipArgs, [string]$What)
    for ($try = 1; $try -le 3; $try++) {
        Write-Host ""
        Write-Host "== $What (attempt $try of 3) ==" -ForegroundColor Cyan
        & $py -m pip install --no-warn-script-location --disable-pip-version-check @PipArgs
        if ($LASTEXITCODE -eq 0) { return }
        Write-Host "Failed, retrying in 10 seconds (often a short network error)..." -ForegroundColor Yellow
        Start-Sleep -Seconds 10
    }
    throw "Could not install: $What. Check the internet connection and run 'Repair AI Vision Search' from the Start menu."
}

try {
    Write-Host "AI Vision Search - installing libraries. Keep this window open." -ForegroundColor Green
    if ($useGpu) { Write-Host "NVIDIA GPU option selected." -ForegroundColor Green }

    if (-not (Test-Path (Join-Path $root "python\Lib\site-packages\pip"))) {
        Write-Host "== Setting up pip ==" -ForegroundColor Cyan
        & $py (Join-Path $root "get-pip.py") --no-warn-script-location --disable-pip-version-check
        if ($LASTEXITCODE -ne 0) { throw "Could not set up pip. Check the internet connection." }
    }

    Invoke-Pip @("-r", (Join-Path $appDir "requirements.txt")) "main libraries (about 1.4 GB)"
    Invoke-Pip @("--no-deps", "-r", (Join-Path $appDir "requirements-plates.txt")) "number plate reader"

    if ($useGpu) {
        Invoke-Pip @("--force-reinstall", "--no-deps", "torch==2.14.1+cu126", "torchvision==0.29.1+cu126",
                     "--index-url", "https://download.pytorch.org/whl/cu126") "GPU build of torch (about 2.6 GB)"
        # onnxruntime and onnxruntime-gpu share one folder: removing either deletes files of the other,
        # and a plain install then reports "already satisfied". Remove both, then force a clean copy.
        & $py -m pip uninstall -y onnxruntime onnxruntime-gpu | Out-Null
        Invoke-Pip @("--force-reinstall", "--no-deps", "onnxruntime-gpu==1.23.2") "GPU build of onnxruntime"
    }

    Write-Host ""
    Write-Host "== Checking the libraries ==" -ForegroundColor Cyan
    # Through Out-String so the error text also lands in setup.log.
    $check = & $py -c "import torch, cv2, faiss, insightface, ultralytics, flask, onnxruntime, requests, psutil, PIL, scipy, skimage; print('torch', torch.__version__, '| GPU available:', torch.cuda.is_available())" 2>&1 | Out-String
    $checkFailed = $LASTEXITCODE -ne 0
    Write-Host $check
    if ($checkFailed) { throw "The libraries were installed but do not load. See setup.log." }

    # ffmpeg cuts video clips; install it once for the whole computer if it is missing.
    $haveFfmpeg = (Get-Command ffmpeg -ErrorAction SilentlyContinue) -or
                  (Test-Path "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Gyan.FFmpeg*")
    if (-not $haveFfmpeg) {
        Write-Host "== Installing ffmpeg ==" -ForegroundColor Cyan
        try {
            winget install --id Gyan.FFmpeg -e --silent --accept-package-agreements --accept-source-agreements
        } catch {
            Write-Host "Could not install ffmpeg automatically. Install it from https://www.gyan.dev/ffmpeg/builds/ ; clips will not be cut without it." -ForegroundColor Yellow
        }
    }

    Set-Content -Path $done -Value (Get-Date -Format s)
    Write-Host ""
    Write-Host "Setup finished." -ForegroundColor Green
    Start-Sleep -Seconds 3
    exit 0
}
catch {
    Write-Host ""
    Write-Host "SETUP FAILED: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Details are in $root\setup.log"
    Read-Host "Press Enter to close"
    exit 1
}
finally {
    Stop-Transcript | Out-Null
}
