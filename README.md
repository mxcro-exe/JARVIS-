    <div align="center">

    <img src="./assets/live-banner.svg" alt="JARVIS AI Live Animated Banner" width="100%"/>

    <br/>

    [![Download](https://img.shields.io/badge/PACKAGE-DOWNLOAD-00E5FF?style=for-the-badge&logo=github)](https://github.com/mxcro-exe/JARVIS-/releases/tag/v1.0-release)
    [![Owner](https://img.shields.io/badge/MAINTAINER-mxcro--exe-0F172A?style=for-the-badge&logo=github)](https://github.com/mxcro-exe)
    [![Status](https://img.shields.io/badge/STATUS-OFFLINE_FIRST-10B981?style=for-the-badge)]()

    </div>

    ---

    ## Overview

    Full 10-phase offline-first **Windows desktop & Android AI assistant** featuring local **Ollama + Qwen3** tool calling, CPU voice pipeline (`openWakeWord` + `faster-whisper` + `Piper`/`edge-tts`), PySide6 **Floating Orb & Hologram HUD**, webcam hand-gesture mouse control, system alerts, and **Wireless ADB Android control**.

    > **Package Download:** [Download `main.jarvis.zip` (1.35 GB)](https://github.com/mxcro-exe/JARVIS-/releases/tag/v1.0-release)

    ## Key Highlights

    - **Local-First Intelligence** — Runs tool-calling LLM reasoning locally via Ollama + `qwen3:4b`.
- **Hands-Free Voice Pipeline** — Wake word (`hey_jarvis`), Whisper STT, and Piper/edge-tts voice response.
- **Hologram Orb HUD** — Floating PySide6 orb + webcam hand-gesture pointer control.
- **Wireless Android Bridge** — ADB automation, notifications & desktop control unified in one runtime.

    ## Architecture

    ```mermaid
    flowchart LR
  Mic["Wake Word + Whisper"] --> Brain["Ollama Qwen3 Tool Calling"]
  Brain --> TTS["Piper / edge-tts"]
  Brain --> Sys["Windows + Wireless ADB"]
  Brain --> HUD["PySide6 Hologram Orb"]
    ```

    ## Structure

    | Component | Details |
    |---|---|
    | **Contents** | `jarvis/`, `plugins/`, `packaging/`, `tests/`, `jarvis_app.py`, `jarvis_cli.py`, Release `main.jarvis.zip` |
    | **Visuals** | `assets/live-banner.svg` & `assets/footer-wave.svg` |
    | **Release Package** | [Download `main.jarvis.zip` (1.35 GB)](https://github.com/mxcro-exe/JARVIS-/releases/tag/v1.0-release) |

    ## Quick Start

    ```powershell
pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File install_ollama.ps1
powershell -ExecutionPolicy Bypass -File setup_voice.ps1
python jarvis_app.py
```

    ## Notes

    > Runs locally with Ollama — keep any personal API tokens inside local environment variables.

    <div align="center">
    <br/>
    <img src="./assets/footer-wave.svg" alt="JARVIS AI Footer" width="100%"/>
    </div>
