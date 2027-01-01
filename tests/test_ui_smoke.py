"""Offscreen Qt UI smoke tests for FloatingOrb, HologramWindow, SetupWizard, and Tray."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from jarvis.ui.hologram import AlertToast, HologramWindow
from jarvis.ui.orb import FloatingOrb
from jarvis.ui.theme import build_stylesheet
from jarvis.ui.wizard import SetupWizard


def test_ui_components_instantiate_offscreen(app, tmp_path):
    app.config.config_path = str(tmp_path / "test_config.yaml")
    qt_app = QApplication.instance() or QApplication([])
    assert qt_app is not None
    assert "HoloShell" in build_stylesheet("cyan")

    orb = FloatingOrb(size=72, theme="cyan", performance_mode=True)
    orb.set_state("thinking")
    orb.set_indicators(mic=True, cam=False)
    orb.repaint()

    win = HologramWindow(app)
    assert win.tabs.count() == 8
    win._refresh_telemetry()
    win._refresh_tasks()
    win._refresh_log()
    win.mem_input.setText("UI memory test")
    win._add_memory_ui()
    assert win.mem_list.count() >= 1
    win._on_android_event({"state": "connected"})
    assert "CONNECTED" in win.adb_status_lbl.text()
    win._apply_settings()

    toast = AlertToast("Test", "Hello HUD", theme="emerald")
    toast.close()

    wiz = SetupWizard(app)
    assert wiz.stack.count() == 5

    win.close()
    orb.close()
    wiz.close()


def test_gui_confirmer_main_thread_no_deadlock(monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    from jarvis.core.permissions import ConfirmationRequest, RISK_MEDIUM
    from jarvis.ui.hologram import GuiConfirmer

    qt_app = QApplication.instance() or QApplication([])
    assert qt_app is not None
    c = GuiConfirmer()
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: self.buttons()[0])

    req = ConfirmationRequest(tool="android_setting", risk=RISK_MEDIUM, args={"setting": "flashlight"}, description="Toggle flashlight")
    res = c.confirm(req)
    assert res.allowed is True
