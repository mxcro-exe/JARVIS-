"""Always-on-top draggable Floating Orb widget with state animations."""
from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QMenu, QWidget

from .theme import get_palette


class FloatingOrb(QWidget):
    """Draggable, edge-snapping circular HUD orb showing live JARVIS state."""

    clicked = Signal()
    toggle_voice_requested = Signal()
    toggle_gesture_requested = Signal()
    kill_switch_requested = Signal()
    quit_requested = Signal()

    def __init__(self, size: int = 76, theme: str = "cyan", performance_mode: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._orb_size = max(48, min(140, int(size)))
        self._theme = theme
        self._performance_mode = performance_mode
        self._state = "idle"
        self._mic_active = False
        self._cam_active = False
        self._audio_level = 0.0
        self._phase = 0.0
        self._drag_offset: QPoint | None = None
        self._drag_moved = False

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(self._orb_size + 24, self._orb_size + 24)
        self.setToolTip("JARVIS — Click to open panel, right-click for quick actions")

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(66 if performance_mode else 16)
        self._place_default()

    def _place_default(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        self.move(geo.right() - self.width() - 24, geo.bottom() - self.height() - 48)

    def set_theme(self, theme: str, performance_mode: bool | None = None) -> None:
        self._theme = theme
        if performance_mode is not None:
            self._performance_mode = performance_mode
            self._timer.setInterval(66 if performance_mode else 16)
        self.update()

    def set_orb_size(self, size: int) -> None:
        self._orb_size = max(48, min(140, int(size)))
        self.setFixedSize(self._orb_size + 24, self._orb_size + 24)
        self.update()

    def set_state(self, state: str, audio_level: float | None = None) -> None:
        self._state = state or "idle"
        if audio_level is not None:
            self._audio_level = max(0.0, min(1.0, float(audio_level)))
        self.update()

    def set_indicators(self, mic: bool | None = None, cam: bool | None = None) -> None:
        if mic is not None:
            self._mic_active = mic
        if cam is not None:
            self._cam_active = cam
        self.update()

    def _tick(self) -> None:
        step = 0.04 if self._state == "idle" else (0.14 if self._state == "thinking" else 0.09)
        self._phase = (self._phase + step) % (math.pi * 200)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pal = get_palette(self._theme)
        accent = QColor(pal["accent"])
        if self._state == "alert":
            accent = QColor(pal["danger"] if int(self._phase * 4) % 2 == 0 else pal["warn"])
        elif self._state == "listening":
            accent = QColor(pal["ok"])

        cx = self.width() / 2.0
        cy = self.height() / 2.0
        radius = self._orb_size / 2.0
        pulse = 0.5 + 0.5 * math.sin(self._phase)
        if self._state == "speaking":
            pulse = max(pulse, self._audio_level)

        if not self._performance_mode:
            glow = QRadialGradient(cx, cy, radius + 12)
            c1 = QColor(accent)
            c1.setAlpha(int(95 + 75 * pulse))
            c2 = QColor(accent)
            c2.setAlpha(0)
            glow.setColorAt(0.45, c1)
            glow.setColorAt(1.0, c2)
            p.setBrush(glow)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QRectF(cx - radius - 10, cy - radius - 10, (radius + 10) * 2, (radius + 10) * 2))

        core_grad = QRadialGradient(cx, cy, radius)
        core_grad.setColorAt(0.0, QColor(12, 34, 54, 240))
        core_grad.setColorAt(0.7, QColor(6, 18, 32, 235))
        core_grad.setColorAt(1.0, QColor(accent.red(), accent.green(), accent.blue(), 190))
        p.setBrush(core_grad)
        p.setPen(QPen(accent, 2.0))
        p.drawEllipse(QRectF(cx - radius, cy - radius, radius * 2, radius * 2))

        # Rotating arc reactor ring
        ring_r = radius * 0.72
        angle_deg = int((self._phase * 57.3) % 360)
        p.setPen(QPen(accent, 2.5))
        p.drawArc(QRectF(cx - ring_r, cy - ring_r, ring_r * 2, ring_r * 2), angle_deg * 16, 110 * 16)
        p.drawArc(QRectF(cx - ring_r, cy - ring_r, ring_r * 2, ring_r * 2), (angle_deg + 180) * 16, 110 * 16)

        if self._state in ("listening", "speaking"):
            wave_r = radius * (0.45 + 0.25 * pulse)
            p.setPen(QPen(QColor(255, 255, 255, 200), 1.8))
            p.drawEllipse(QRectF(cx - wave_r, cy - wave_r, wave_r * 2, wave_r * 2))

        # Inner core text
        p.setPen(QColor("#FFFFFF"))
        p.drawText(QRectF(cx - radius, cy - radius, radius * 2, radius * 2), Qt.AlignmentFlag.AlignCenter, "J")

        # Mic / Camera hardware indicators
        if self._mic_active:
            p.setBrush(QColor("#06D6A0"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QRectF(cx + radius - 10, cy - radius + 2, 9, 9))
        if self._cam_active:
            p.setBrush(QColor("#FFB703"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QRectF(cx - radius + 2, cy - radius + 2, 9, 9))

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._drag_moved = False
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            target = event.globalPosition().toPoint() - self._drag_offset
            if (target - self.pos()).manhattanLength() > 4:
                self._drag_moved = True
            self.move(target)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            was_drag = self._drag_moved
            self._drag_offset = None
            if was_drag:
                self._snap_to_edge()
            else:
                self.clicked.emit()
            event.accept()

    def _snap_to_edge(self) -> None:
        screen = QGuiApplication.screenAt(self.frameGeometry().center()) or QGuiApplication.primaryScreen()
        if not screen:
            return
        geo = screen.availableGeometry()
        x, y = self.x(), self.y()
        dist_left = abs(x - geo.left())
        dist_right = abs((geo.right() - self.width()) - x)
        snap_x = geo.left() + 8 if dist_left < dist_right else geo.right() - self.width() - 8
        snap_y = max(geo.top() + 8, min(geo.bottom() - self.height() - 8, y))
        self.move(snap_x, snap_y)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = QMenu(self)
        menu.addAction("Open Hologram Panel", self.clicked.emit)
        menu.addAction("Toggle Voice Mic", self.toggle_voice_requested.emit)
        menu.addAction("Toggle Hand Gestures", self.toggle_gesture_requested.emit)
        menu.addSeparator()
        menu.addAction("Emergency Kill Switch", self.kill_switch_requested.emit)
        menu.addAction("Quit JARVIS", self.quit_requested.emit)
        menu.exec(event.globalPos())
