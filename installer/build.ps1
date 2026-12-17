# Builds installer\Output\AIVisionSearch-Setup-<version>.exe
# Needs Inno Setup 6 (winget install JRSoftware.InnoSetup) and internet for the first build.

$ErrorActionPreference = "Stop"
$here  = Split-Path -Parent $MyInvocation.MyCommand.Path
$build = Join-Path $here "build"
New-Item -ItemType Directory -Force $build | Out-Null

# 1. Embedded Python 3.10.11 (the last 3.10 release with a Windows download)
$zip = Join-Path $build "python-embed.zip"
if (-not (Test-Path $zip)) {
    Invoke-WebRequest "https://www.python.org/ftp/python/3.10.11/python-3.10.11-embed-amd64.zip" -OutFile $zip
}
$pyDir = Join-Path $build "python"
if (Test-Path $pyDir) { Remove-Item -Recurse -Force $pyDir }
Expand-Archive $zip -DestinationPath $pyDir

# Let the embedded Python find pip packages and the program folder (..\app).
Set-Content -Path (Join-Path $pyDir "python310._pth") -Encoding ascii -Value @(
    "python310.zip",
    ".",
    "Lib\site-packages",
    "..\app",
    "import site"
)

# 2. pip bootstrap
$getPip = Join-Path $build "get-pip.py"
if (-not (Test-Path $getPip)) { Invoke-WebRequest "https://bootstrap.pypa.io/get-pip.py" -OutFile $getPip }

# 3. Marker file copied only when the GPU option is ticked
Set-Content -Path (Join-Path $build "gpu.flag") -Value "gpu"

# 4. Compile
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
          "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 not found. Install it with: winget install JRSoftware.InnoSetup" }
& $iscc (Join-Path $here "AIVisionSearch.iss")
if ($LASTEXITCODE -ne 0) { throw "ISCC failed" }

# 5. Copy with a fixed name, so the README link .../releases/latest/download/AIVisionSearch-Setup.exe
#    always reaches the newest release.
$out = Join-Path $here "Output"
Get-ChildItem $out -Filter "AIVisionSearch-Setup-*.exe" | Sort-Object LastWriteTime | Select-Object -Last 1 |
    Copy-Item -Destination (Join-Path $out "AIVisionSearch-Setup.exe") -Force
Get-ChildItem (Join-Path $here "Output") | Select-Object Name, @{n="MB"; e={[math]::Round($_.Length / 1MB, 1)}}
