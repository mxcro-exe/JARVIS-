# JARVIS Phase 2 setup: preload all voice models (wake word, Whisper, Piper).
# Run once after `pip install -r requirements.txt`:
#   powershell -ExecutionPolicy Bypass -File setup_voice.ps1

$ErrorActionPreference = "Continue"

Write-Host "==> Checking Python packages..." -ForegroundColor Cyan
python -c "import faster_whisper, openwakeword, piper, sounddevice; print('all voice packages import OK')"
if ($LASTEXITCODE -ne 0) { Write-Host "    Install them first: pip install -r requirements.txt" -ForegroundColor Red; exit 1 }

Write-Host "==> Downloading wake word models (hey_jarvis)..." -ForegroundColor Cyan
python -c @"
from openwakeword.utils import download_models
download_models(['hey_jarvis'])
print('wake models ready')
"@

Write-Host "==> Preloading faster-whisper small (int8, ~460 MB, one time)..." -ForegroundColor Cyan
python -c @"
from faster_whisper.utils import download_model
path = download_model('small')
print('whisper model ready at', path)
"@

Write-Host "==> Downloading Piper voice en_US-lessac-medium..." -ForegroundColor Cyan
python -c @"
from piper.download_voices import download_voice
from pathlib import Path
import os
target = Path(os.path.expandvars('%APPDATA%/Jarvis/voices'))
target.mkdir(parents=True, exist_ok=True)
download_voice('en_US-lessac-medium', target)
print('piper voice ready in', target)
"@

Write-Host "==> Listing microphones..." -ForegroundColor Cyan
python -c @"
import sounddevice as sd
for i, dev in enumerate(sd.query_devices()):
    if dev['max_input_channels'] > 0:
        default = ' (default)' if i == sd.default.device[0] else ''
        print(f'  [{i}] {dev["name"]}{default}')
"@

Write-Host ""
Write-Host "Voice is ready. Test with:" -ForegroundColor Green
Write-Host "    python jarvis_cli.py --mock --voice test     # mic + whisper self-test"
Write-Host "    python jarvis_cli.py --mock --voice wake     # wake-word assistant (offline brain)"
Write-Host "    python jarvis_cli.py --voice                 # wake-word assistant with Ollama"
Write-Host ""
Write-Host "Notes:" -ForegroundColor DarkGray
Write-Host "  - STT runs on CPU (int8); VRAM stays free for qwen3:4b."
Write-Host "  - Barge-in: while JARVIS speaks, say 'hey jarvis' to interrupt instantly."
Write-Host "  - Tamil replies use edge-tts when online; offline replies use the English Piper voice."
