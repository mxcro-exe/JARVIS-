<div align="center">

<img src="assets/banner.svg" alt="J.A.R.V.I.S. — Offline-First Desktop & Android AI Assistant HUD" width="100%">

<br><br>

**10-Phase Offline-First Windows Desktop & Wireless ADB Android Command Core**  
`Ollama Qwen3` · `openWakeWord + faster-whisper + Piper` · `PySide6 Orb & 8-Tab Hologram` · `MediaPipe Gestures` · `FLAG_SECURE Guard`

[![Local LLM](https://img.shields.io/badge/Brain-Ollama_Qwen3_4B_%2F_8B-050814?style=for-the-badge&logo=ollama&logoColor=22D3EE)](#-command--tool-architecture)
[![Voice Stack](https://img.shields.io/badge/Voice-Whisper_%2B_Piper_%2B_VAD-050814?style=for-the-badge&logoColor=A78BFA)](#-10-phase-engineering-toolchain)
[![PySide6 HUD](https://img.shields.io/badge/GUI-PySide6_Orb_%2B_Hologram-050814?style=for-the-badge&logo=qt&logoColor=41CD52)](#-10-phase-engineering-toolchain)
[![MediaPipe](https://img.shields.io/badge/Vision-MediaPipe_Hand_Mouse-050814?style=for-the-badge&logo=opencv&logoColor=38BDF8)](#-10-phase-engineering-toolchain)
[![Android ADB](https://img.shields.io/badge/Android-Wireless_ADB_%2B_scrcpy-050814?style=for-the-badge&logo=android&logoColor=3DDC84)](#-3-tier-safety--permission-matrix)

[**🧠 Command Flow**](#-command--tool-architecture) &nbsp;•&nbsp; [**🧰 10-Phase Stack**](#-10-phase-engineering-toolchain) &nbsp;•&nbsp; [**🛡️ Safety Matrix**](#-3-tier-safety--permission-matrix) &nbsp;•&nbsp; [**🚀 Launch & Flags**](#-target-launch-modes--cli-flags)

</div>

> [!NOTE]
> **10-Phase Architectural Blueprint:** This repository publishes the complete system specification, safety model, and command documentation (`README.md` + `assets/banner.svg`) for **J.A.R.V.I.S.** — supporting **English, தமிழ், and Tanglish** voice/text commands. Runtime Python modules (`jarvis/`, `plugins/`, `packaging/`, `jarvis_app.py`, `jarvis_cli.py`) reflect the target layout and are pending commit.

---

## 🧠 Command & Tool Architecture

```mermaid
flowchart TD
    IN_V["🎙️ CPU Voice Pipeline<br/>openWakeWord -> webrtcvad -> faster-whisper"] --> NORM["🗣️ EN / தமிழ் / Tanglish<br/>Command Normalizer"]
    IN_G["🖐️ Vision Pipeline<br/>MediaPipe + OpenCV Gestures"] --> CORE["🧠 Qwen3 4B/8B Router & Planner<br/>OllamaLLM / MockLLM"]
    IN_T["🪩 PySide6 Floating Orb<br/>8-Tab Hologram HUD & CLI"] --> CORE
    NORM --> CORE

    CORE <--> MEM["💾 Hybrid SQLite Memory<br/>Cosine + Keyword Recall"]
    CORE --> GATE{"🛡️ 3-Tier Risk Gate"}

    GATE -->|"Tier 1: Read-Only"| SAFE["⚡ Instant Tools<br/>System, OCR, Weather, Info"]
    GATE -->|"Tier 2: Guarded Write"| CONF["✅ HUD / Voice Confirm<br/>Files + Undo, pywinauto, Macros"]
    GATE -->|"Tier 3: Mobile Control"| ADB["📱 Wireless ADB + scrcpy<br/>FLAG_SECURE & UPI Blocker"]

    SAFE --> OUT["🔊 Piper / SAPI / edge-tts + ActionLog"]
    CONF --> OUT
    ADB --> OUT

    style IN_V fill:#0f172a,stroke:#38bdf8,color:#e0f2fe
    style IN_G fill:#0f172a,stroke:#2dd4bf,color:#ccfbf1
    style IN_T fill:#0f172a,stroke:#818cf8,color:#e0e7ff
    style CORE fill:#312e81,stroke:#a78bfa,color:#f5f3ff
    style MEM fill:#1e293b,stroke:#60a5fa,color:#eff6ff
    style GATE fill:#78350f,stroke:#fbbf24,color:#fef3c7
    style SAFE fill:#064e3b,stroke:#34d399,color:#ecfdf5
    style CONF fill:#1e3a8a,stroke:#60a5fa,color:#eff6ff
    style ADB fill:#7f1d1d,stroke:#f87171,color:#fef2f2
    style OUT fill:#134e4a,stroke:#2dd4bf,color:#ccfbf1
```

---

## 🧰 10-Phase Engineering Toolchain

<table>
<tr>
<th width="50%" align="left">🧠 Brain, Voice & HUD Stack</th>
<th width="50%" align="left">🛠️ Automation, Vision & Packaging</th>
</tr>
<tr>
<td valign="top">

- 🤖 **Local Brain (`jarvis/brain/`):** `Ollama` + `qwen3:4b` (4 GB VRAM) / `qwen3:8b`, `MockLLM` offline test double, query router, multi-step verification planner, cosine + keyword SQLite memory (`memory.py`)
- 🎙️ **CPU Voice (`jarvis/audio/`):** `openWakeWord` (`hey_jarvis`), `webrtcvad` (with energy fallback), `faster-whisper` (`small int8`) + Tanglish normalizer, `Piper` / `SAPI` offline & `edge-tts` Tamil speech
- 🪩 **Hologram UI (`jarvis/ui/`):** `PySide6` translucent Floating Orb, 8-tab Hologram HUD, First-Run Wizard, & System Tray

</td>
<td valign="top">

- 🖐️ **Hand Gestures (`jarvis/tools/`):** `MediaPipe` + `OpenCV` webcam cursor & gesture control alongside `pywinauto`, reversible File tools (+ Undo), OCR, Daily briefing & Web search
- 📱 **Android Wireless (`jarvis/tools/android/`):** `adb_client.py` + `scrcpy` screen mirroring with automatic banking/UPI blocking
- 🔌 **Plugins & `.exe` Build:** Drop-in `@tool` extension folder (`plugins/`), `PyInstaller` single-dir `.exe`, and Inno Setup installer (`packaging/build.ps1`)

</td>
</tr>
</table>

---

## 🛡️ 3-Tier Safety & Permission Matrix

| Tier | Policy Behavior | Protected Scope & Guardrails |
| :---: | --- | --- |
| **Tier 1** | ⚡ Runs Immediately | Read-only system telemetry, OCR reading, weather, web lookup, memory recall |
| **Tier 2** | ✅ Explicit HUD / Voice Confirm | File writes/deletes (backed by reversible Undo & `ActionLog`), `pywinauto` UI actions, macros |
| **Tier 3** | 🛑 Strict Mobile & Privacy Blocks | Enforces **`FLAG_SECURE`** & UPI/banking app blocking; never reads private WhatsApp SQLite DBs |
| **Kill Switch** | 🔴 One-Click Instant Cut | **`android_kill_switch`** halts mic capture, webcam gestures, and ADB socket immediately |

*Secrets Protection:* Passwords, Telegram tokens, and optional Android PINs are stored exclusively in **Windows Credential Manager (`keyring`)** — never plaintext configuration files.

---

## 🚀 Target Launch Modes & CLI Flags

<details open>
<summary><b>Target Commands, CLI Flags & Evaluation Suite</b></summary>

```powershell
# 1️⃣ Install dependencies, Ollama (qwen3:4b) & CPU voice weights
pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File install_ollama.ps1
powershell -ExecutionPolicy Bypass -File setup_voice.ps1

# 2️⃣ Launch Modes
python jarvis_app.py                     # 🪩 Hologram GUI + Floating Orb + Tray + Wizard
python jarvis_app.py --mock              # 🧪 Full GUI via MockLLM (zero Ollama dependency)
python jarvis_cli.py --mock --voice wake # 🎙️ Voice wake-word loop in CLI mock mode

# 3️⃣ Packaging & Multilingual Evaluations
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
python -m pytest tests -v
python eval_commands.py --backend ollama --lang ta
```

**Supported `jarvis_cli.py` flags:** `--once "command"` · `--model qwen3:8b` · `--think on` · `--mock` · `--yes` · `--tools` · `--voice [wake|always|ptt]` · `--data-dir PATH`

</details>

<details>
<summary><b>📁 Repository Baseline & Target 10-Phase Tree</b></summary>

```text
JARVIS-/
├── assets/banner.svg       # 🎨 Holographic HUD banner (committed)
├── README.md               # 📄 10-phase architectural specification (committed)
└── [Target Runtime Modules Pending Commit]
    ├── jarvis/             # core/ · brain/ · audio/ · tools/ (incl. android/) · ui/
    ├── plugins/            # Drop-in @tool extensions
    ├── packaging/          # jarvis.spec · jarvis_setup.iss · build.ps1
    ├── jarvis_app.py & jarvis_cli.py
    └── install_ollama.ps1 · setup_voice.ps1 · eval_commands.py · requirements.txt
```

</details>
