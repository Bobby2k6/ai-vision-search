# Starts AI Vision Search and opens it in the browser.
# The server log stays in this window; close the window to stop the server.

$root   = Split-Path -Parent $MyInvocation.MyCommand.Path
$py     = Join-Path $root "python\python.exe"
$appDir = Join-Path $root "app"
$port   = 8000
$url    = "http://localhost:$port"
$host.UI.RawUI.WindowTitle = "AI Vision Search - server (close this window to stop)"

function Test-Server {
    try { Invoke-WebRequest "http://127.0.0.1:$port/" -UseBasicParsing -TimeoutSec 2 | Out-Null; return $true }
    catch { return $false }
}

# Already running: just open the page.
if (Test-Server) { Start-Process $url; exit 0 }

# Finish the library setup if it did not complete during installation.
if (-not (Test-Path (Join-Path $root "setup.done"))) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $root "setup_env.ps1")
    if ($LASTEXITCODE -ne 0) { exit 1 }
}

Set-Location $appDir
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env" }

# First Google Drive sign-in, only when the department's credentials.json is present.
if ((Test-Path "credentials.json") -and -not (Test-Path "token.json")) {
    Write-Host "Google Drive sign-in: a browser window will open. Sign in with the department's Google account." -ForegroundColor Cyan
    & $py setup_gdrive_auth.py
}
if (-not (Test-Path "credentials.json")) {
    Write-Host "No Google Drive credentials.json: Drive footage is off. 'My Videos' uploads still work." -ForegroundColor Yellow
    Write-Host "To connect Drive later, put credentials.json in $appDir and start again." -ForegroundColor Yellow
}

# Open the browser once the server answers. The first start downloads about 690 MB of models.
$wait = "for (`$i = 0; `$i -lt 600; `$i++) { try { Invoke-WebRequest 'http://127.0.0.1:$port/' -UseBasicParsing -TimeoutSec 2 | Out-Null; Start-Process '$url'; break } catch { Start-Sleep -Seconds 2 } }"
Start-Process powershell -WindowStyle Hidden -ArgumentList @("-NoProfile", "-Command", $wait)

Write-Host "Starting the server. The first start downloads the AI models (about 7 minutes)." -ForegroundColor Green
Write-Host "The page opens at $url when ready. Other computers on the network use http://<this computer's IP>:$port" -ForegroundColor Green
& $py run.py serve --port $port
Write-Host ""
Read-Host "The server stopped. Press Enter to close"
