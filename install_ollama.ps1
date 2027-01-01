# JARVIS one-time setup: install Ollama and pull the local model.
# Run in PowerShell:  powershell -ExecutionPolicy Bypass -File install_ollama.ps1

$ErrorActionPreference = "Stop"

function Get-OllamaExe {
    $cmd = Get-Command ollama -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $local = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
    if (Test-Path $local) { return $local }
    return $null
}

Write-Host "==> Checking Ollama..." -ForegroundColor Cyan

$ollamaExe = Get-OllamaExe
if ($ollamaExe) {
    Write-Host "    Ollama CLI found: $ollamaExe" -ForegroundColor Green
} else {
    Write-Host "    Ollama not found. Installing with winget..." -ForegroundColor Yellow
    winget install --id Ollama.Ollama -e --accept-source-agreements --accept-package-agreements
    $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path", "User")
    $ollamaExe = Get-OllamaExe
    if (-not $ollamaExe) {
        Write-Host "    If the CLI is still not found, open a NEW terminal and rerun this script." -ForegroundColor Yellow
        exit 0
    }
}

Write-Host "==> Starting Ollama server (background)..." -ForegroundColor Cyan
Start-Process -FilePath $ollamaExe -ArgumentList "serve" -WindowStyle Hidden
Start-Sleep -Seconds 3

$models = @("qwen3:4b")
foreach ($model in $models) {
    $exists = & $ollamaExe list | Select-String -SimpleMatch $model
    if ($exists) {
        Write-Host "    $model already present." -ForegroundColor Green
    } else {
        Write-Host "    Pulling $model (about 2.6 GB for the 4B - only downloads once)..." -ForegroundColor Cyan
        & $ollamaExe pull $model
    }
}

Write-Host ""
Write-Host "Done. Keep 'ollama serve' running, then start JARVIS with:" -ForegroundColor Green
Write-Host "    python jarvis_cli.py" -ForegroundColor White
Write-Host ""
Write-Host "Optional bigger brain for hard questions (needs ~6.5 GB VRAM/RAM):" -ForegroundColor DarkGray
Write-Host "    ollama pull qwen3:8b       # then run: python jarvis_cli.py --model qwen3:8b" -ForegroundColor DarkGray
