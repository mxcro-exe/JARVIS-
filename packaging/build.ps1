# Build JARVIS.exe (PyInstaller one-folder) and JARVIS_Setup.exe (Inno Setup)
$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "==> Running pytest suite before build..." -ForegroundColor Cyan
python -m pytest tests -q
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "==> Building PyInstaller one-folder dist\Jarvis\Jarvis.exe..." -ForegroundColor Cyan
if (Test-Path "dist\_staging") { Remove-Item "dist\_staging" -Recurse -Force }
pyinstaller --noconfirm --clean --distpath dist\_staging packaging\jarvis.spec
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
if (-not (Test-Path "dist\Jarvis")) { New-Item -ItemType Directory -Force "dist\Jarvis" | Out-Null }
robocopy "dist\_staging\Jarvis" "dist\Jarvis" /MIR /NFL /NDL /NJH /NJS | Out-Null
if ($LASTEXITCODE -ge 8) { exit $LASTEXITCODE }
Remove-Item "dist\_staging" -Recurse -Force -ErrorAction SilentlyContinue

$Iscc = Get-Command iscc -ErrorAction SilentlyContinue
if ($Iscc) {
    Write-Host "==> Building Inno Setup installer dist\JARVIS_Setup.exe..." -ForegroundColor Cyan
    & $Iscc.Source "packaging\jarvis_setup.iss"
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Host "Installer created: dist\JARVIS_Setup.exe" -ForegroundColor Green
} else {
    Write-Host "Inno Setup (iscc) not found on PATH; dist\Jarvis\Jarvis.exe is ready." -ForegroundColor Yellow
}
