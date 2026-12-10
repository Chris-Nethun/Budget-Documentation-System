<#
.SYNOPSIS
    Builds the standalone PyInstaller Python backend, builds the React + Electron
    desktop application, and compiles the portable Windows installer (Setup.exe)
    using Inno Setup 6.
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\build_installer.ps1
#>

[CmdletBinding()]
param(
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$AppDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$FrontendDir = Join-Path $AppDir "frontend"

Set-Location $AppDir

Write-Host "=== 1. Bundling Python backend (desktop_api.py) with PyInstaller ===" -ForegroundColor Cyan
$pyinstaller = Get-Command pyinstaller -ErrorAction SilentlyContinue
if (-not $pyinstaller) {
    throw "PyInstaller is not installed. Run: pip install pyinstaller"
}

& pyinstaller --noconfirm --clean "$AppDir\backend.spec"
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed with exit code $LASTEXITCODE."
}

$backendExe = Join-Path $AppDir "dist\backend\desktop_api.exe"
if (-not (Test-Path $backendExe)) {
    throw "Expected bundled backend executable not found at: $backendExe"
}
Write-Host "Bundled backend executable ready: $backendExe" -ForegroundColor Green

Write-Host "`n=== 2. Building React UI and packaging Electron desktop app ===" -ForegroundColor Cyan
Set-Location $FrontendDir

if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    & npm.cmd install
    if ($LASTEXITCODE -ne 0) {
        throw "npm install failed with exit code $LASTEXITCODE."
    }
}

& npm.cmd run pack:dir
if ($LASTEXITCODE -ne 0) {
    throw "Electron desktop build failed with exit code $LASTEXITCODE."
}

$unpackedDir = Join-Path $FrontendDir "dist\win-unpacked"
if (-not (Test-Path $unpackedDir)) {
    throw "Expected unpacked Electron app not found at: $unpackedDir"
}
Write-Host "Standalone unpacked desktop app ready: $unpackedDir" -ForegroundColor Green

Set-Location $AppDir

if ($SkipInstaller) {
    Write-Host "`nSkipping Inno Setup step (-SkipInstaller)." -ForegroundColor Yellow
    exit 0
}

Write-Host "`n=== 3. Building Windows Installer (BudgetDocSystem_Setup.exe) via Inno Setup ===" -ForegroundColor Cyan
$isccCandidates = @(
    (Get-Command iscc -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source),
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    "C:\Program Files\Inno Setup 6\ISCC.exe",
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) }

$iscc = $isccCandidates | Select-Object -First 1
if (-not $iscc) {
    Write-Warning "Inno Setup 6 (ISCC.exe) was not found on this PC."
    Write-Host "Install Inno Setup 6 from: https://jrsoftware.org/isdl.php" -ForegroundColor Yellow
    Write-Host "Then run either:" -ForegroundColor Yellow
    Write-Host "  .\build_installer.ps1" -ForegroundColor White
    Write-Host "  or open BudgetApp.iss in Inno Setup Compiler and click Build -> Compile." -ForegroundColor White
    exit 0
}

& $iscc "$AppDir\BudgetApp.iss"
if ($LASTEXITCODE -ne 0) {
    throw "Inno Setup compilation failed with exit code $LASTEXITCODE."
}

$setupExe = Join-Path $AppDir "installer_output\BudgetDocSystem_Setup.exe"
Write-Host "`nInstaller created successfully: $setupExe" -ForegroundColor Green
