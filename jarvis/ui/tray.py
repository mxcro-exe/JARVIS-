"""System tray icon and optional global hotkeys."""
from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

logger = logging.getLogger("jarvis.ui.tray")


def make_jarvis_icon(accent_hex: str = "#00E5FF") -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(QColor(0, 0, 0, 0))
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QColor(8, 22, 36))
    p.setPen(QPen(QColor(accent_hex), 4))
    p.drawEllipse(6, 6, 52, 52)
    p.setPen(QPen(QColor("#FFFFFF"), 3))
    p.drawEllipse(18, 18, 28, 28)
    p.end()
    return QIcon(pix)


class JarvisTray(QSystemTrayIcon):
    show_panel = Signal()
    toggle_orb = Signal()
    toggle_voice = Signal()
    toggle_gesture = Signal()
    kill_all = Signal()
    open_wizard = Signal()
    quit_app = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(make_jarvis_icon(), parent)
        self.setToolTip("JARVIS Desktop AI Assistant")
        menu = QMenu()
        menu.addAction("Show / Hide Hologram Panel", self.show_panel.emit)
        menu.addAction("Show / Hide Floating Orb", self.toggle_orb.emit)
        menu.addSeparator()
        menu.addAction("Toggle Voice Listening", self.toggle_voice.emit)
        menu.addAction("Toggle Hand Gestures", self.toggle_gesture.emit)
        menu.addAction("First-Run Setup Wizard", self.open_wizard.emit)
        menu.addSeparator()
        kill_action = QAction("EMERGENCY KILL SWITCH (Mic + Cam + ADB)", menu)
        kill_action.triggered.connect(self.kill_all.emit)
        menu.addAction(kill_action)
        menu.addAction("Quit JARVIS", self.quit_app.emit)
        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)

    def _on_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.show_panel.emit()


class GlobalHotkeyManager(QObject):
    """Registers non-blocking global hotkeys via the `keyboard` package if permitted."""

    toggle_panel = Signal()
    push_to_talk = Signal()

    def __init__(self, config, parent=None) -> None:
        super().__init__(parent)
        self.config = config
        self._handles: list = []

    def start(self) -> bool:
        try:
            import keyboard

            toggle_key = str(self.config.get("ui.hotkey_toggle", "ctrl+alt+j")).strip()
            ptt_key = str(self.config.get("ui.hotkey_ptt", "ctrl+alt+space")).strip()
            if toggle_key:
                self._handles.append(keyboard.add_hotkey(toggle_key, self.toggle_panel.emit))
            if ptt_key:
                self._handles.append(keyboard.add_hotkey(ptt_key, self.push_to_talk.emit))
            return True
        except Exception as exc:
            logger.info("Global hotkeys disabled (%s)", exc)
            return False

    def stop(self) -> None:
        try:
            import keyboard

            for h in self._handles:
                try:
                    keyboard.remove_hotkey(h)
                except Exception:
                    pass
        except Exception:
            pass
        self._handles.clear()
