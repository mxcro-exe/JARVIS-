"""First-Run Setup Wizard: checks Ollama, voice models, hardware, and optional integrations."""
from __future__ import annotations

import os
import shutil
import subprocess

from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
import subprocess
import threading

from PySide6.QtCore import QObject, Signal

from jarvis.core.os_permissions import run_startup_permission_check
from jarvis.core.process import get_global_process_tracker


class _WizardStatusRelay(QObject):
    status_ready = Signal(object, str)


def _safe_set_label_text(lbl: QLabel, text: str) -> None:
    try:
        lbl.setText(text)
    except RuntimeError:
        pass


class SetupWizard(QDialog):
    """Multi-step onboarding wizard for JARVIS Desktop AI."""

    def __init__(self, app, parent=None) -> None:
        super().__init__(parent)
        self.app = app
        self.setWindowTitle("JARVIS First-Run Setup Wizard")
        self.resize(580, 420)

        layout = QVBoxLayout(self)
        self.title = QLabel("JARVIS FIRST-RUN SETUP")
        self.title.setObjectName("TitleLabel")
        layout.addWidget(self.title)

        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)

        self._build_page_ollama()
        self._build_page_voice_hardware()
        self._build_page_persona_theme()
        self._build_page_integrations()
        self._build_page_permissions()

        nav = QHBoxLayout()
        self.back_btn = QPushButton("Back")
        self.next_btn = QPushButton("Next")
        self.finish_btn = QPushButton("Finish & Save")
        self.back_btn.clicked.connect(self._prev)
        self.next_btn.clicked.connect(self._next)
        self.finish_btn.clicked.connect(self._finish)
        nav.addStretch(1)
        nav.addWidget(self.back_btn)
        nav.addWidget(self.next_btn)
        nav.addWidget(self.finish_btn)
        layout.addLayout(nav)
        self._sync_nav()

    def _build_page_ollama(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Step 1/5 — JARVIS Hybrid AI Brain (Cloud Frontier + Local Ollama Backup)"))
        info = QLabel(
            "For instant (<1s) Tamil/Tanglish intelligence, Screen Vision, & 0 MB laptop RAM, "
            "paste a free Google Gemini (aistudio.google.com) or Groq (console.groq.com) key below.\n"
            "Local Ollama remains ready automatically whenever offline."
        )
        info.setWordWrap(True)
        lay.addWidget(info)

        cform = QFormLayout()
        self.wiz_cloud_prov = QComboBox()
        self.wiz_cloud_prov.addItems(["gemini", "groq", "openrouter", "openai", "custom"])
        self.wiz_cloud_prov.setCurrentText(str(self.app.config.get("brain.cloud.provider", "gemini")))
        self.wiz_cloud_key = QLineEdit()
        self.wiz_cloud_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.wiz_cloud_key.setPlaceholderText("Optional: Paste API key (stored in Windows Credential Manager)")
        cform.addRow("Cloud Provider:", self.wiz_cloud_prov)
        cform.addRow("Cloud API Key:", self.wiz_cloud_key)
        lay.addLayout(cform)

        self.ollama_status = QLabel("Click 'Check Ollama' to inspect local fallback runtime.")
        self.ollama_status.setWordWrap(True)
        lay.addWidget(self.ollama_status)
        btn_row = QHBoxLayout()
        check_btn = QPushButton("Check Ollama & Models")
        check_btn.clicked.connect(self._check_ollama)
        install_btn = QPushButton("Run install_ollama.ps1")
        install_btn.clicked.connect(self._run_ollama_install)
        btn_row.addWidget(check_btn)
        btn_row.addWidget(install_btn)
        lay.addLayout(btn_row)
        self.mock_chk = QCheckBox("Use Mock Brain if neither Cloud nor Ollama is available")
        self.mock_chk.setChecked(bool(self.app.config.get("brain.dry_run", False)))
        lay.addWidget(self.mock_chk)
        lay.addStretch(1)
        self.stack.addWidget(w)

    def _check_ollama(self) -> None:
        cli = shutil.which("ollama")
        avail = hasattr(self.app.llm, "is_available") and self.app.llm.is_available()
        if avail:
            models = self.app.llm.list_models() if hasattr(self.app.llm, "list_models") else []
            self.ollama_status.setText(f"Ollama server ONLINE. Models: {', '.join(models) or 'none pulled yet'}")
        elif cli:
            self.ollama_status.setText(f"Ollama CLI found at {cli}, but server isn't responding. Start 'ollama serve'.")
        else:
            self.ollama_status.setText("Ollama CLI not found. Click 'Run install_ollama.ps1' or use Mock Brain.")

    @staticmethod
    def _script_path(name: str) -> str:
        import sys

        for base in (os.getcwd(), getattr(sys, "_MEIPASS", ""), os.path.dirname(sys.executable)):
            if base:
                cand = os.path.join(base, name)
                if os.path.isfile(cand):
                    return os.path.abspath(cand)
        return ""

    def _ensure_relay(self) -> _WizardStatusRelay:
        relay = getattr(self, "_status_relay", None)
        if relay is None:
            relay = _WizardStatusRelay(self)
            relay.status_ready.connect(_safe_set_label_text)
            self._status_relay = relay
        return relay

    def _run_setup_script(self, script_name: str, label: QLabel) -> None:
        script = self._script_path(script_name)
        if not script:
            label.setText(f"Could not find {script_name}.")
            return
        relay = self._ensure_relay()
        label.setText(f"Running {script_name} silently in background...")

        def _worker() -> None:
            try:
                tracker = get_global_process_tracker()
                proc = tracker.popen_hidden(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script],
                    label=f"wizard:{script_name}",
                    hide_window=True,
                    sw_hide=True,
                    capture_output=True,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
                last_line = ""
                if proc.stdout is not None:
                    for raw in proc.stdout:
                        line = raw.strip()
                        if line:
                            last_line = line
                            relay.status_ready.emit(label, f"{script_name}: {line[:100]}")
                rc = proc.wait()
                if rc == 0:
                    relay.status_ready.emit(label, f"{script_name} completed successfully.")
                else:
                    msg = last_line or f"exited with code {rc}"
                    relay.status_ready.emit(label, f"{script_name} finished (code {rc}): {msg[:100]}")
            except Exception as exc:
                relay.status_ready.emit(label, f"{script_name} failed: {exc}")

        threading.Thread(target=_worker, name=f"jarvis-wizard-{script_name}", daemon=True).start()

    def _run_ollama_install(self) -> None:
        self._run_setup_script("install_ollama.ps1", self.ollama_status)

    def _build_page_voice_hardware(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Step 2/5 — Voice Models (Whisper + Piper + openWakeWord) & Hardware"))
        self.hw_status = QLabel("Click 'Check Mic & Voice' to test hardware.")
        self.hw_status.setWordWrap(True)
        lay.addWidget(self.hw_status)
        btn_row = QHBoxLayout()
        test_btn = QPushButton("Check Mic & Camera")
        test_btn.clicked.connect(self._check_hardware)
        voice_btn = QPushButton("Download Voice Models (setup_voice.ps1)")
        voice_btn.clicked.connect(self._run_voice_setup)
        btn_row.addWidget(test_btn)
        btn_row.addWidget(voice_btn)
        lay.addLayout(btn_row)
        lay.addStretch(1)
        self.stack.addWidget(w)

    def _check_hardware(self) -> None:
        mics = []
        try:
            from ..audio.devices import list_input_devices

            mics = [d.name for d in list_input_devices()]
        except Exception as exc:
            mics = [f"Mic check error: {exc}"]
        cam_ok = False
        try:
            import cv2

            cap = cv2.VideoCapture(0)
            cam_ok = cap.isOpened()
            cap.release()
        except Exception:
            cam_ok = False
        self.hw_status.setText(f"Microphones: {', '.join(mics[:3])}\nWebcam #0 ready: {cam_ok}")

    def _run_voice_setup(self) -> None:
        self._run_setup_script("setup_voice.ps1", self.hw_status)

    def _build_page_persona_theme(self) -> None:
        w = QWidget()
        form = QFormLayout(w)
        self.name_edit = QLineEdit(str(self.app.config.get("assistant.name", "JARVIS")))
        self.mode_combo = QComboBox()
        self.mode_combo.addItems(["friend", "professional", "silent"])
        self.mode_combo.setCurrentText(str(self.app.config.get("assistant.mode", "friend")))
        self.theme_combo = QComboBox()
        self.theme_combo.addItems(["cyan", "emerald", "amber", "crimson"])
        self.theme_combo.setCurrentText(str(self.app.config.get("ui.theme", "cyan")))
        self.perf_chk = QCheckBox("Enable Performance Mode (lightweight HUD animations)")
        self.perf_chk.setChecked(bool(self.app.config.get("ui.performance_mode", False)))
        form.addRow("Assistant Name:", self.name_edit)
        form.addRow("Persona Mode:", self.mode_combo)
        form.addRow("HUD Theme:", self.theme_combo)
        form.addRow("", self.perf_chk)
        self.stack.addWidget(w)

    def _build_page_integrations(self) -> None:
        w = QWidget()
        form = QFormLayout(w)
        self.email_edit = QLineEdit(str(self.app.config.get("comms.email.address", "")))
        self.email_pass = QLineEdit()
        self.email_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self.email_pass.setPlaceholderText("Stored in Windows Credential Manager (never plain text)")
        self.tg_token = QLineEdit()
        self.tg_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.tg_token.setPlaceholderText("Optional Telegram Bot Token")
        self.adb_ip = QLineEdit(str(self.app.context.extras["android"].last_paired_ip or ""))
        self.adb_ip.setPlaceholderText("Optional Android Wireless ADB IP:Port")
        form.addRow("Email (IMAP/SMTP):", self.email_edit)
        form.addRow("Email App Password:", self.email_pass)
        form.addRow("Telegram Bot Token:", self.tg_token)
        form.addRow("Android IP:Port:", self.adb_ip)
        self.stack.addWidget(w)

    def _check_os_permissions_now(self) -> None:
        relay = self._ensure_relay()
        self.perm_status.setText("Checking Windows OS & service permissions...")

        def _worker() -> None:
            try:
                report = run_startup_permission_check(
                    self.app,
                    request_os_prompts=True,
                    probe_camera=False,
                    emit_alert=False,
                )
                checks = report.get("checks", [])
                passed = sum(1 for c in checks if c.get("ok"))
                total = len(checks)
                failed = [c["name"] for c in checks if not c.get("ok") and not c.get("optional")]
                if failed:
                    text = f"OS Self-Check: {passed}/{total} checks OK. Missing required: {', '.join(failed)}."
                else:
                    opt_missing = [c["name"] for c in checks if not c.get("ok") and c.get("optional")]
                    if opt_missing:
                        text = f"OS Self-Check: {passed}/{total} checks OK (optional notes: {', '.join(opt_missing)})."
                    else:
                        text = f"OS Self-Check: All {total} checks OK."
                relay.status_ready.emit(self.perm_status, text)
            except Exception as exc:
                relay.status_ready.emit(self.perm_status, f"Permission self-check failed: {exc}")

        threading.Thread(target=_worker, name="jarvis-wizard-perm-check", daemon=True).start()

    def _build_page_permissions(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(QLabel("Step 5/5 — Safety & Permissions Review"))
        lay.addWidget(QLabel(
            "• Safe tools (open apps, read files, check status) run immediately.\n"
            "• Medium tools (move files, close apps, UI clicks) ask confirmation once.\n"
            "• Dangerous tools (delete, shell commands, shutdown, send email/SMS/call) ALWAYS confirm.\n"
            "• Banking/UPI Android screens (FLAG_SECURE) are automatically blocked.\n"
            "• Secrets are stored in Windows Credential Manager (keyring), never plain text."
        ))
        self.power_chk = QCheckBox("Allow PC shutdown/restart/sleep commands (with 30s abort grace)")
        self.power_chk.setChecked(bool(self.app.config.get("tools.power_commands_enabled", True)))
        lay.addWidget(self.power_chk)
        perm_btn = QPushButton("Check OS Permissions")
        perm_btn.clicked.connect(self._check_os_permissions_now)
        lay.addWidget(perm_btn)
        self.perm_status = QLabel("OS permissions will also be checked automatically on startup.")
        self.perm_status.setWordWrap(True)
        lay.addWidget(self.perm_status)
        lay.addStretch(1)
        self.stack.addWidget(w)

    def _sync_nav(self) -> None:
        idx = self.stack.currentIndex()
        last = self.stack.count() - 1
        self.back_btn.setEnabled(idx > 0)
        self.next_btn.setVisible(idx < last)
        self.finish_btn.setVisible(idx == last)

    def _prev(self) -> None:
        self.stack.setCurrentIndex(max(0, self.stack.currentIndex() - 1))
        self._sync_nav()

    def _next(self) -> None:
        self.stack.setCurrentIndex(min(self.stack.count() - 1, self.stack.currentIndex() + 1))
        self._sync_nav()

    def _finish(self) -> None:
        cfg = self.app.config
        cfg.set("assistant.name", self.name_edit.text().strip() or "JARVIS")
        cfg.set("assistant.mode", self.mode_combo.currentText())
        cfg.set("ui.theme", self.theme_combo.currentText())
        cfg.set("ui.performance_mode", self.perf_chk.isChecked())
        cfg.set("brain.dry_run", self.mock_chk.isChecked())
        cfg.set("tools.power_commands_enabled", self.power_chk.isChecked())
        if self.email_edit.text().strip():
            cfg.set("comms.email.address", self.email_edit.text().strip())
        secrets = self.app.context.extras.get("secrets")
        if secrets:
            wiz_key = self.wiz_cloud_key.text().strip()
            if wiz_key:
                from ..brain.llm import CLOUD_PROVIDER_PRESETS

                prov = self.wiz_cloud_prov.currentText()
                cfg.set("brain.provider", "hybrid")
                cfg.set("brain.cloud.provider", prov)
                cfg.set("brain.cloud.model", CLOUD_PROVIDER_PRESETS[prov]["default_model"])
                secrets.set_secret(f"cloud_api_key_{prov}", wiz_key)
                secrets.set_secret("cloud_api_key", wiz_key)
            if self.email_pass.text().strip():
                secrets.set_secret("email_app_password", self.email_pass.text().strip())
            if self.tg_token.text().strip():
                secrets.set_secret("telegram_bot_token", self.tg_token.text().strip())
        if self.adb_ip.text().strip():
            self.app.context.extras["android"].last_paired_ip = self.adb_ip.text().strip()
        cfg.set("ui.first_run_complete", True)
        try:
            cfg.save()
        except Exception:
            pass
        if not cfg.get("brain.dry_run", False):
            from ..brain.llm import build_llm

            new_llm = build_llm(
                cfg,
                mock=False,
                secrets=secrets,
                connectivity=self.app.context.extras.get("connectivity"),
            )
            self.app.llm = new_llm
            self.app.agent.llm = new_llm
            self.app.agent.router._available_models_fn = getattr(new_llm, "list_models", None)
        self.accept()
