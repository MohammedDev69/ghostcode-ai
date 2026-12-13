#requires -Version 5.1
<#
Build GhostCode AI.

  .\build\build.ps1                 # tests, icons, one-folder + one-file, release
  .\build\build.ps1 -SkipTests      # packaging only
  .\build\build.ps1 -OneFolderOnly  # faster developer build

Run from the repository root with the virtual environment available at .venv.
No administrator rights are needed.
#>
param(
    [switch]$SkipTests,
    [switch]$OneFolderOnly,
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Virtual environment not found at $python. Create it with: uv venv --python 3.13 .venv"
}

$exeName = "GhostCodeAI"
$icon = Join-Path $root "assets\app.ico"
$manifest = Join-Path $root "build\app.manifest"
$versionFile = Join-Path $root "build\version_info.txt"

$excludes = @(
    "--exclude-module", "tkinter",
    "--exclude-module", "pytest",
    "--exclude-module", "PyInstaller",
    "--exclude-module", "setuptools",
    "--exclude-module", "pip",
    "--exclude-module", "PySide6.QtWebEngineCore",
    "--exclude-module", "PySide6.QtWebEngineWidgets",
    "--exclude-module", "PySide6.QtWebEngineQuick",
    "--exclude-module", "PySide6.QtQuick",
    "--exclude-module", "PySide6.QtQml",
    "--exclude-module", "PySide6.QtQuick3D",
    "--exclude-module", "PySide6.Qt3DCore",
    "--exclude-module", "PySide6.QtMultimedia",
    "--exclude-module", "PySide6.QtMultimediaWidgets",
    "--exclude-module", "PySide6.QtPdf",
    "--exclude-module", "PySide6.QtPdfWidgets",
    "--exclude-module", "PySide6.QtSql",
    "--exclude-module", "PySide6.QtTest",
    "--exclude-module", "PySide6.QtDesigner",
    "--exclude-module", "PySide6.QtHelp",
    "--exclude-module", "PySide6.QtCharts",
    "--exclude-module", "PySide6.QtDataVisualization",
    "--exclude-module", "PySide6.QtGraphs",
    "--exclude-module", "PySide6.QtBluetooth",
    "--exclude-module", "PySide6.QtNfc",
    "--exclude-module", "PySide6.QtPositioning",
    "--exclude-module", "PySide6.QtSerialPort",
    "--exclude-module", "PySide6.QtSensors",
    "--exclude-module", "PySide6.QtSpatialAudio",
    "--exclude-module", "PySide6.QtWebChannel",
    "--exclude-module", "PySide6.QtWebSockets",
    "--exclude-module", "PySide6.QtRemoteObjects",
    "--exclude-module", "PySide6.QtScxml",
    "--exclude-module", "PySide6.QtStateMachine",
    "--exclude-module", "PySide6.QtSvg",
    "--exclude-module", "PySide6.QtSvgWidgets",
    "--exclude-module", "PySide6.QtOpenGL",
    "--exclude-module", "PySide6.QtOpenGLWidgets",
    "--exclude-module", "PySide6.QtHttpServer",
    "--exclude-module", "PySide6.QtGraphsWidgets"
)

if ($Clean) {
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path $root "dist")
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path $root "build\pyinstaller-onedir")
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path $root "build\pyinstaller-onefile")
}

Write-Host "==> Generating icons" -ForegroundColor Cyan
& $python (Join-Path $root "build\make_icons.py")
if ($LASTEXITCODE -ne 0) { throw "Icon generation failed" }

if (-not $SkipTests) {
    Write-Host "==> Running test suite" -ForegroundColor Cyan
    & $python -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Tests failed" }
}

function Invoke-PyInstaller {
    param([string]$Mode, [string]$WorkPath)
    # PyInstaller writes progress to stderr; do not let strict mode treat that
    # as a terminating error.
    $ErrorActionPreference = "Continue"
    $pyiArgs = @(
        "-m", "PyInstaller",
        "--noconfirm", "--clean", "--log-level", "WARN",
        $Mode,
        "--windowed",
        "--name", $exeName,
        "--icon", $icon,
        "--manifest", $manifest,
        "--version-file", $versionFile,
        "--distpath", (Join-Path $root "dist"),
        "--workpath", $WorkPath,
        "--specpath", (Join-Path $root "build"),
        "--hidden-import", "PySide6.QtNetwork"
    ) + $excludes + @((Join-Path $root "main.py"))
    & $python @pyiArgs 2>&1 | ForEach-Object { Write-Host $_ }
    $pyiExit = $LASTEXITCODE
    if ($pyiExit -ne 0) { throw "PyInstaller $Mode build failed with exit code $pyiExit" }
}

Write-Host "==> Building one-folder bundle" -ForegroundColor Cyan
Invoke-PyInstaller -Mode "--onedir" -WorkPath (Join-Path $root "build\pyinstaller-onedir")

Write-Host "==> Verifying one-folder executable" -ForegroundColor Cyan
& $python (Join-Path $root "build\verify_exe.py") (Join-Path $root "dist\$exeName\$exeName.exe") --json (Join-Path $root "build\manifest-onedir.json")
if ($LASTEXITCODE -ne 0) { throw "One-folder manifest verification failed" }

if (-not $OneFolderOnly) {
    Write-Host "==> Building one-file executable" -ForegroundColor Cyan
    Invoke-PyInstaller -Mode "--onefile" -WorkPath (Join-Path $root "build\pyinstaller-onefile")

    Write-Host "==> Verifying one-file executable" -ForegroundColor Cyan
    & $python (Join-Path $root "build\verify_exe.py") (Join-Path $root "dist\$exeName.exe") --json (Join-Path $root "build\manifest-onefile.json")
    if ($LASTEXITCODE -ne 0) { throw "One-file manifest verification failed" }

    Write-Host "==> Assembling release folder" -ForegroundColor Cyan
    $release = Join-Path $root "release"
    New-Item -ItemType Directory -Force -Path $release | Out-Null
    Copy-Item -Force (Join-Path $root "dist\$exeName.exe") (Join-Path $release "$exeName.exe")
    foreach ($doc in @("README.txt", "CONFIGURATION.txt", "TROUBLESHOOTING.txt", "LICENSE.txt")) {
        $source = Join-Path $root "release-src\$doc"
        if (Test-Path $source) { Copy-Item -Force $source (Join-Path $release $doc) }
    }
    $hash = (Get-FileHash -Algorithm SHA256 (Join-Path $release "$exeName.exe")).Hash
    $size = [math]::Round((Get-Item (Join-Path $release "$exeName.exe")).Length / 1MB, 1)
    "SHA256  $hash`r`nSize    $size MB" | Set-Content -Encoding UTF8 (Join-Path $release "SHA256.txt")
    Write-Host "Release ready: $release" -ForegroundColor Green
}

Write-Host "Build complete." -ForegroundColor Green
