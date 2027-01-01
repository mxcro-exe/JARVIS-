#!/usr/bin/env python3
"""JARVIS Desktop GUI entry point (Floating Orb + Hologram HUD + Tray + Hotkeys)."""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="JARVIS Desktop Hologram UI")
    p.add_argument("--config", help="Path to config.yaml")
    p.add_argument("--data-dir", help="Override data directory")
    p.add_argument("--mock", action="store_true", help="Run with built-in mock brain")
    p.add_argument("--wizard", action="store_true", help="Force open First-Run Setup Wizard")
    p.add_argument("--no-orb", action="store_true", help="Start directly with the main panel only")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    from PySide6.QtWidgets import QApplication

    from jarvis.core.app import build_app
    from jarvis.ui.hologram import GuiConfirmer, HologramWindow
    from jarvis.ui.orb import FloatingOrb
    from jarvis.ui.tray import GlobalHotkeyManager, JarvisTray
    from jarvis.ui.wizard import SetupWizard

    args = parse_args(argv)
    qt_app = QApplication(sys.argv)
    qt_app.setQuitOnLastWindowClosed(False)

    confirmer = GuiConfirmer()
    app = build_app(config_path=args.config, data_dir=args.data_dir, mock=args.mock, confirmer=confirmer)
    app.start_background_services()

    def open_wizard() -> None:
        wiz = SetupWizard(app)
        wiz.exec()

    window = HologramWindow(app, on_open_wizard=open_wizard)
    confirmer.parent_widget = window

    orb = FloatingOrb(
        size=int(app.config.get("ui.orb_size", 76)),
        theme=str(app.config.get("ui.theme", "cyan")),
        performance_mode=bool(app.config.get("ui.performance_mode", False)),
    )

    def toggle_panel() -> None:
        if window.isVisible():
            window.hide()
        else:
            window.show()
            window.raise_()
            window.activateWindow()

    orb.clicked.connect(toggle_panel)
    orb.toggle_voice_requested.connect(
        lambda: window._stop_voice()
        if window.voice_controller and window.voice_controller.running
        else window._start_voice()
    )
    orb.toggle_gesture_requested.connect(
        lambda: window._gesture_stop()
        if app.context.extras["gesture"].running
        else window._gesture_start()
    )
    orb.kill_switch_requested.connect(window.emergency_kill_switch)
    window.orb_state_changed.connect(orb.set_state)
    window.orb_style_changed.connect(lambda th, pf, sz: (orb.set_theme(th, pf), orb.set_orb_size(sz)))
    window.hw_indicators_changed.connect(orb.set_indicators)

    tray = JarvisTray(window)
    tray.show_panel.connect(toggle_panel)
    tray.toggle_orb.connect(lambda: orb.hide() if orb.isVisible() else orb.show())
    tray.toggle_voice.connect(orb.toggle_voice_requested.emit)
    tray.toggle_gesture.connect(orb.toggle_gesture_requested.emit)
    tray.open_wizard.connect(open_wizard)
    tray.kill_all.connect(window.emergency_kill_switch)

    hotkeys = GlobalHotkeyManager(app.config, window)
    hotkeys.toggle_panel.connect(toggle_panel)
    hotkeys.push_to_talk.connect(window._ptt_start)
    hotkeys.start()

    closed = {"done": False}

    def quit_all() -> None:
        if closed["done"]:
            return
        closed["done"] = True
        hotkeys.stop()
        app.close()
        qt_app.quit()

    orb.quit_requested.connect(quit_all)
    tray.quit_app.connect(quit_all)
    qt_app.aboutToQuit.connect(quit_all)
    tray.show()

    if not args.no_orb:
        orb.show()
    window.show()

    if args.wizard or not app.config.get("ui.first_run_complete", False):
        open_wizard()

    return qt_app.exec()


if __name__ == "__main__":
    sys.exit(main())
