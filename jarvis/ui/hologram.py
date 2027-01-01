"""Hologram main HUD window, arc-reactor backdrop, inline GuiConfirmer, and toast alerts."""
from __future__ import annotations

import json
import os
import threading
from typing import Any

from PySide6.QtCore import QObject, QPoint, QRectF, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..core.permissions import RISK_DANGEROUS, ConfirmationRequest, ConfirmationResult, Confirmer
from .theme import build_stylesheet, get_palette


class ConfirmBridge(QObject):
    """Marshals background-thread permission confirmations safely to the Qt GUI thread."""

    requested = Signal(object, object, object)


class GuiConfirmer(Confirmer):
    def __init__(self, parent_widget=None) -> None:
        self.parent_widget = parent_widget
        self.bridge = ConfirmBridge()
        self.bridge.requested.connect(self._show_dialog, Qt.ConnectionType.QueuedConnection)

    def _show_dialog(self, request: ConfirmationRequest, done_ev: threading.Event, holder: dict) -> None:
        box = QMessageBox(self.parent_widget)
        box.setWindowTitle(f"JARVIS Permission [{request.risk.upper()}]")
        box.setIcon(
            QMessageBox.Icon.Critical if request.risk == RISK_DANGEROUS else QMessageBox.Icon.Warning
        )
        args_str = json.dumps(request.args, ensure_ascii=False, indent=2)
        box.setText(f"{request.description}\n\nTool: {request.tool}  |  Source: {request.source}")
        box.setDetailedText(args_str)
        btn_yes = box.addButton("Allow Once", QMessageBox.ButtonRole.AcceptRole)
        btn_session = None
        if request.risk != RISK_DANGEROUS:
            btn_session = box.addButton("Allow This Session", QMessageBox.ButtonRole.ActionRole)
        btn_no = box.addButton("Deny", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_no)
        box.exec()
        clicked = box.clickedButton()
        if clicked == btn_yes:
            holder["result"] = ConfirmationResult(allowed=True)
        elif btn_session is not None and clicked == btn_session:
            holder["result"] = ConfirmationResult(allowed=True, remember_session=True)
        else:
            holder["result"] = ConfirmationResult(allowed=False)
        done_ev.set()

    def confirm(self, request: ConfirmationRequest) -> ConfirmationResult:
        done_ev = threading.Event()
        holder: dict[str, ConfirmationResult] = {}
        app_inst = QApplication.instance()
        if app_inst is not None and QThread.currentThread() == app_inst.thread():
            self._show_dialog(request, done_ev, holder)
            return holder.get("result", ConfirmationResult(allowed=False))
        self.bridge.requested.emit(request, done_ev, holder)
        if not done_ev.wait(timeout=max(10, request.timeout)):
            return ConfirmationResult(allowed=False)
        return holder.get("result", ConfirmationResult(allowed=False))


class AlertToast(QFrame):
    """Non-blocking holographic toast popup in the bottom-right corner."""

    def __init__(self, title: str, message: str, theme: str = "cyan", level: str = "info") -> None:
        super().__init__()
        self.setObjectName("HoloShell")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setStyleSheet(build_stylesheet(theme))
        lay = QVBoxLayout(self)
        t_lbl = QLabel(f"[{level.upper()}] {title}")
        t_lbl.setObjectName("TitleLabel")
        m_lbl = QLabel(message)
        m_lbl.setWordWrap(True)
        lay.addWidget(t_lbl)
        lay.addWidget(m_lbl)
        self.resize(320, 96)
        screen = QGuiApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            self.move(geo.right() - self.width() - 20, geo.bottom() - self.height() - 20)
        QTimer.singleShot(5500, self.close)


class HoloBackdrop(QFrame):
    """Holographic shell frame with optional grid, corner brackets, and scan line."""

    def __init__(self, theme: str = "cyan", performance_mode: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("HoloShell")
        self._theme = theme
        self._performance_mode = performance_mode
        self._scan_y = 0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._advance)
        if not performance_mode:
            self._timer.start(45)

    def set_options(self, theme: str, performance_mode: bool) -> None:
        self._theme = theme
        self._performance_mode = performance_mode
        if performance_mode:
            self._timer.stop()
        elif not self._timer.isActive():
            self._timer.start(45)
        self.update()

    def _advance(self) -> None:
        h = max(1, self.height())
        self._scan_y = (self._scan_y + 4) % h
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if self._performance_mode:
            return
        p = QPainter(self)
        pal = get_palette(self._theme)
        accent = QColor(pal["accent"])

        # Subtle HUD grid
        grid_c = QColor(accent)
        grid_c.setAlpha(18)
        p.setPen(QPen(grid_c, 1))
        w, h = self.width(), self.height()
        for x in range(24, w, 36):
            p.drawLine(x, 8, x, h - 8)
        for y in range(24, h, 36):
            p.drawLine(8, y, w - 8, y)

        # Scan line
        scan_c = QColor(accent)
        scan_c.setAlpha(45)
        p.setPen(QPen(scan_c, 2))
        p.drawLine(12, self._scan_y, w - 12, self._scan_y)

        # Rotating arc-reactor HUD watermark rings + subtle holographic flicker
        arc_c = QColor(accent)
        arc_c.setAlpha(28 if (self._scan_y % 37 == 0) else 20)
        cx, cy = w - 64, 52
        angle = int((self._scan_y * 2) % 360)
        p.setPen(QPen(arc_c, 2.0))
        p.drawArc(QRectF(cx - 24, cy - 24, 48, 48), angle * 16, 120 * 16)
        p.drawArc(QRectF(cx - 15, cy - 15, 30, 30), (-angle * 2) * 16, 150 * 16)

        # Corner HUD brackets
        p.setPen(QPen(accent, 2.5))
        b = 18
        p.drawLine(4, 4, 4 + b, 4)
        p.drawLine(4, 4, 4, 4 + b)
        p.drawLine(w - 4, 4, w - 4 - b, 4)
        p.drawLine(w - 4, 4, w - 4, 4 + b)
        p.drawLine(4, h - 4, 4 + b, h - 4)
        p.drawLine(4, h - 4, 4, h - 4 - b)
        p.drawLine(w - 4, h - 4, w - 4 - b, h - 4)
        p.drawLine(w - 4, h - 4, w - 4, h - 4 - b)


class UiEventBridge(QObject):
    chat_delta = Signal(str)
    chat_tool = Signal(str)
    chat_done = Signal(str)
    voice_event = Signal(dict)
    alert_event = Signal(dict)
    android_event = Signal(dict)
    gesture_frame = Signal(object)
    gesture_error = Signal(dict)
    gesture_state = Signal(dict)
    tool_output = Signal(object, str)
    ai_test_result = Signal(str)


class HologramWindow(QMainWindow):
    """Main frameless JARVIS Hologram Dashboard with 8 full-control tabs."""

    orb_state_changed = Signal(str)
    orb_style_changed = Signal(str, bool, int)
    hw_indicators_changed = Signal(object, object)

    def __init__(self, app, voice_controller=None, on_open_wizard=None) -> None:
        super().__init__()
        self.app = app
        self.voice_controller = voice_controller
        self.on_open_wizard = on_open_wizard
        self._drag_pos: QPoint | None = None
        self._active_toasts: list[AlertToast] = []

        self.bridge = UiEventBridge()
        self.bridge.chat_delta.connect(self._on_chat_delta)
        self.bridge.chat_tool.connect(self._on_chat_tool)
        self.bridge.chat_done.connect(self._on_chat_done)
        self.bridge.voice_event.connect(self._on_voice_event)
        self.bridge.alert_event.connect(self._on_alert_event)
        self.bridge.android_event.connect(self._on_android_event)
        self.bridge.gesture_frame.connect(self._on_gesture_frame)
        self.bridge.gesture_error.connect(self._on_gesture_error)
        self.bridge.gesture_state.connect(self._on_gesture_state)
        self.bridge.tool_output.connect(lambda box, txt: box.setPlainText(txt))
        self.bridge.ai_test_result.connect(lambda txt: getattr(self, "cloud_status_lbl", None) and self.cloud_status_lbl.setText(txt))

        self.setWindowTitle("JARVIS Hologram Interface")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.resize(1040, 680)

        theme = str(app.config.get("ui.theme", "cyan"))
        perf = bool(app.config.get("ui.performance_mode", False))
        font = str(app.config.get("ui.font_family", "Consolas"))
        dark = bool(app.config.get("ui.dark_mode", True))

        self.shell = HoloBackdrop(theme=theme, performance_mode=perf)
        self.setCentralWidget(self.shell)
        self.setStyleSheet(build_stylesheet(theme, font, dark))

        root = QVBoxLayout(self.shell)
        root.setContentsMargins(14, 12, 14, 14)
        root.setSpacing(10)

        root.addLayout(self._build_header())
        root.addWidget(self._build_telemetry_bar())

        self.tabs = QTabWidget()
        root.addWidget(self.tabs, 1)
        self._build_chat_tab()
        self._build_voice_tab()
        self._build_tasks_tab()
        self._build_comms_tab()
        self._build_monitor_tab()
        self._build_gesture_tab()
        self._build_android_tab()
        self._build_settings_tab()

        # Subscribe to EventBus alerts & Android status
        self.app.bus.subscribe("alert", lambda payload: self.bridge.alert_event.emit(payload))
        self.app.bus.subscribe("android.status", lambda payload: self.bridge.android_event.emit(payload))
        self.app.bus.subscribe("gesture.error", lambda payload: self.bridge.gesture_error.emit(payload))
        self.app.bus.subscribe("gesture.state", lambda payload: self.bridge.gesture_state.emit(payload))
        gesture = self.app.context.extras.get("gesture")
        if gesture:
            gesture.on_frame = lambda frame: self.bridge.gesture_frame.emit(frame)

        # Periodic UI telemetry refresh
        self._telemetry_timer = QTimer(self)
        self._telemetry_timer.timeout.connect(self._refresh_telemetry)
        self._telemetry_timer.start(2500)
        self._refresh_telemetry()

    # ---- Header & Telemetry ------------------------------------------------

    def _build_header(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.header_title = QLabel(f"{self.app.config.get('assistant.name', 'JARVIS')} // HOLOGRAM HUD")
        self.header_title.setObjectName("TitleLabel")
        self.net_badge = QLabel("NET: checking")
        self.net_badge.setObjectName("MutedLabel")
        self.model_badge = QLabel(f"LLM: {getattr(self.app.llm, 'badge_text', self.app.llm.model)}")
        self.model_badge.setObjectName("MutedLabel")

        kill_btn = QPushButton("KILL SWITCH")
        kill_btn.setObjectName("DangerBtn")
        kill_btn.clicked.connect(self.emergency_kill_switch)
        min_btn = QPushButton("—")
        min_btn.setFixedWidth(34)
        min_btn.clicked.connect(self.showMinimized)
        hide_btn = QPushButton("✕")
        hide_btn.setFixedWidth(34)
        hide_btn.clicked.connect(self.hide)

        row.addWidget(self.header_title)
        row.addStretch(1)
        row.addWidget(self.net_badge)
        row.addSpacing(12)
        row.addWidget(self.model_badge)
        row.addSpacing(12)
        row.addWidget(kill_btn)
        row.addWidget(min_btn)
        row.addWidget(hide_btn)
        return row

    def _build_telemetry_bar(self) -> QFrame:
        card = QFrame()
        card.setObjectName("HoloCard")
        row = QHBoxLayout(card)
        row.setContentsMargins(10, 6, 10, 6)
        self.cpu_bar = self._mini_bar("CPU")
        self.ram_bar = self._mini_bar("RAM")
        self.disk_bar = self._mini_bar("DISK")
        self.bat_lbl = QLabel("BAT: --")
        self.tools_lbl = QLabel(f"TOOLS: {len(self.app.registry.names())}")
        for title_w, bar in (self.cpu_bar, self.ram_bar, self.disk_bar):
            row.addWidget(title_w)
            row.addWidget(bar, 1)
        row.addWidget(self.bat_lbl)
        row.addWidget(self.tools_lbl)
        return card

    @staticmethod
    def _mini_bar(label: str) -> tuple[QLabel, QProgressBar]:
        lbl = QLabel(f"{label}:")
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setMaximumHeight(16)
        return lbl, bar

    def _refresh_telemetry(self) -> None:
        try:
            import psutil

            cpu = int(round(psutil.cpu_percent(interval=None)))
            ram = int(round(psutil.virtual_memory().percent))
            disk = int(round(psutil.disk_usage(os.path.abspath(os.sep)).percent))
            self.cpu_bar[1].setValue(cpu)
            self.ram_bar[1].setValue(ram)
            self.disk_bar[1].setValue(disk)
            bat = psutil.sensors_battery()
            if bat:
                plug = "⚡" if bat.power_plugged else ""
                self.bat_lbl.setText(f"BAT: {round(bat.percent)}%{plug}")
            else:
                self.bat_lbl.setText("BAT: AC")
        except Exception:
            pass
        conn = self.app.context.extras.get("connectivity")
        if conn is not None:
            online = conn.is_online()
            self.net_badge.setText("NET: ONLINE" if online else "NET: OFFLINE")
        if getattr(self.app.llm, "model", "") != "mock-brain":
            if getattr(self.app.llm, "backend_kind", "ollama") == "cloud":
                self.model_badge.setText(f"LLM: {getattr(self.app.llm, 'badge_text', self.app.llm.model)}")
                return
            perms = self.app.context.extras.get("os_permissions")
            if isinstance(perms, dict):
                net_chk = next((c for c in perms.get("checks", []) if c.get("id") == "network_and_services"), None)
                if net_chk:
                    if not net_chk.get("ollama_up"):
                        self.model_badge.setText(f"LLM: {self.app.llm.model} (OLLAMA OFFLINE)")
                    elif not net_chk.get("ollama_model_ready"):
                        self.model_badge.setText(f"LLM: {self.app.llm.model} (NOT PULLED)")
                    else:
                        self.model_badge.setText(f"LLM: {self.app.llm.model} [LOCAL]")

    # ---- Tab 1: Chat / Console ---------------------------------------------

    def _build_chat_tab(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        self.chat_view = QPlainTextEdit()
        self.chat_view.setReadOnly(True)
        backend_kind = getattr(self.app.llm, "backend_kind", "ollama")
        if getattr(self.app.llm, "model", "") == "mock-brain":
            banner = "JARVIS HUD online (Mock Brain). Type any command in English, Tamil, or Tanglish."
        elif backend_kind == "cloud":
            banner = f"JARVIS HUD online — Cloud AI ready ({getattr(self.app.llm, 'badge_text', self.app.llm.model)} | 0 MB local model RAM)."
        else:
            banner = (
                f"JARVIS HUD online — Local Fallback ({self.app.llm.model}). "
                "Tip: Paste a free Gemini/Groq API key in Log & Settings -> AI Brain for instant Movie-JARVIS Tanglish & Screen Vision."
            )
        self.chat_view.appendPlainText(banner)
        lay.addWidget(self.chat_view, 1)

        row = QHBoxLayout()
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("Ask anything in English / Tanglish or command PC, Screen, Android...")
        self.chat_input.returnPressed.connect(self._send_chat)
        send_btn = QPushButton("Send")
        send_btn.clicked.connect(self._send_chat)
        see_btn = QPushButton("See Screen")
        see_btn.clicked.connect(self._see_screen_chat)
        reset_btn = QPushButton("Reset")
        reset_btn.clicked.connect(self._reset_chat_ui)
        self.chat_speak_chk = QCheckBox("Speak Replies")
        self.chat_speak_chk.setChecked(bool(self.app.config.get("ui.speak_chat_replies", True)))
        row.addWidget(self.chat_input, 1)
        row.addWidget(send_btn)
        row.addWidget(see_btn)
        row.addWidget(reset_btn)
        row.addWidget(self.chat_speak_chk)
        lay.addLayout(row)
        self.tabs.addTab(w, "Chat")

    def _see_screen_chat(self) -> None:
        self.chat_input.setText("Inspect my screen right now and tell me what's on screen or if anything needs attention.")
        self._send_chat()

    def _reset_chat_ui(self) -> None:
        self._chat_gen = getattr(self, "_chat_gen", 0) + 1
        self.app.agent.reset_history()
        self.orb_state_changed.emit("idle")
        self.chat_view.appendPlainText("[history cleared]")

    def _send_chat(self) -> None:
        text = self.chat_input.text().strip()
        if not text:
            return
        self.chat_input.clear()
        self.chat_view.appendPlainText(f"\nYou > {text}")
        self.chat_view.appendPlainText("JARVIS > ")
        self.orb_state_changed.emit("thinking")
        gen = getattr(self, "_chat_gen", 0) + 1
        self._chat_gen = gen

        def _worker() -> None:
            def on_ev(ev: dict) -> None:
                if getattr(self, "_chat_gen", 0) != gen:
                    return
                kind = ev.get("type")
                if kind == "tool_start":
                    self.bridge.chat_tool.emit(f"  -> [{ev.get('risk')}] {ev.get('name')} {ev.get('arguments')}")
                elif kind == "tool_end" and ev.get("record"):
                    rec = ev["record"]
                    self.bridge.chat_tool.emit(f"  <- {'OK' if rec.ok else 'FAIL'}: {rec.preview()}")
                elif kind == "delta":
                    self.bridge.chat_delta.emit(ev.get("content", ""))

            try:
                res = self.app.agent.handle(text, source="gui", on_event=on_ev, stream=True)
                if getattr(self, "_chat_gen", 0) == gen:
                    self.bridge.chat_done.emit(res.text)
            except Exception as exc:
                if getattr(self, "_chat_gen", 0) != gen:
                    return
                msg = str(exc)
                low = msg.lower()
                if "not found" in low or "11434" in low or "connection" in low:
                    msg += "\nTip: Open 'Log & Settings' -> 'Run Setup Wizard' to install Ollama / pull 'qwen3:4b', or launch with --mock."
                self.bridge.chat_done.emit(f"[Error: {msg}]")

        threading.Thread(target=_worker, daemon=True).start()

    def _on_chat_delta(self, chunk: str) -> None:
        cursor = self.chat_view.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        cursor.insertText(chunk)
        self.chat_view.setTextCursor(cursor)

    def _on_chat_tool(self, line: str) -> None:
        self.chat_view.appendPlainText(line)

    def _on_chat_done(self, full_text: str) -> None:
        if full_text and not self.chat_view.toPlainText().endswith(full_text):
            self.chat_view.appendPlainText(full_text)
        self.orb_state_changed.emit("idle")
        speak_chk = getattr(self, "chat_speak_chk", None)
        if (
            speak_chk is not None
            and speak_chk.isChecked()
            and full_text
            and not full_text.startswith("[Error:")
            and os.environ.get("QT_QPA_PLATFORM", "").lower() != "offscreen"
        ):
            tok = getattr(self, "_chat_speak_tok", 0) + 1
            self._chat_speak_tok = tok

            def _speak_reply() -> None:
                try:
                    router = self._get_ui_tts()
                    router.stop()
                    if getattr(self, "_chat_speak_tok", 0) != tok:
                        return
                    tamil_chars = sum(1 for ch in full_text if "\u0B80" <= ch <= "\u0BFF")
                    router.speak(full_text[:650], language="ta" if tamil_chars >= 3 else "")
                except Exception:
                    pass

            threading.Thread(target=_speak_reply, name="jarvis-chat-tts", daemon=True).start()

    # ---- Tab 2: Voice ------------------------------------------------------

    def _build_voice_tab(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        form = QFormLayout()
        self.voice_mode_combo = QComboBox()
        self.voice_mode_combo.addItems(["wake", "always", "ptt"])
        self.voice_mode_combo.setCurrentText(str(self.app.config.get("voice.mode", "wake")))
        self.voice_state_lbl = QLabel("idle")
        self.voice_heard_lbl = QLabel("—")
        self.voice_level_bar = QProgressBar()
        self.voice_level_bar.setRange(0, 100)
        self.voice_level_bar.setMaximumHeight(14)
        form.addRow("Listening Mode:", self.voice_mode_combo)
        form.addRow("Voice State:", self.voice_state_lbl)
        form.addRow("Mic Input Level:", self.voice_level_bar)
        form.addRow("Last Heard:", self.voice_heard_lbl)
        lay.addLayout(form)

        btns = QHBoxLayout()
        start_btn = QPushButton("Start Mic")
        stop_btn = QPushButton("Stop Mic")
        stop_btn.setObjectName("DangerBtn")
        self.ptt_btn = QPushButton("Push-to-Talk (Hold / Click)")
        self.ptt_btn.pressed.connect(self._ptt_pressed)
        self.ptt_btn.released.connect(self._ptt_released)
        mute_tts_btn = QPushButton("Stop Speaking")
        mute_tts_btn.clicked.connect(lambda: threading.Thread(target=self._stop_tts_ui, daemon=True).start())
        start_btn.clicked.connect(self._start_voice)
        stop_btn.clicked.connect(self._stop_voice)
        btns.addWidget(start_btn)
        btns.addWidget(stop_btn)
        btns.addWidget(self.ptt_btn)
        btns.addWidget(mute_tts_btn)
        lay.addLayout(btns)

        self._mic_meter_timer = QTimer(self)
        self._mic_meter_timer.timeout.connect(self._poll_mic_level)
        self._mic_meter_timer.start(120)

        say_row = QHBoxLayout()
        self.tts_input = QLineEdit()
        self.tts_input.setPlaceholderText("Speak text via TTS...")
        say_btn = QPushButton("Speak")
        say_btn.clicked.connect(self._speak_test)
        say_row.addWidget(self.tts_input, 1)
        say_row.addWidget(say_btn)
        lay.addLayout(say_row)
        lay.addStretch(1)
        self.tabs.addTab(w, "Voice")

    def _ensure_voice_session(self):
        if self.voice_controller is None:
            from ..audio.pipeline import VoiceSession

            self.voice_controller = VoiceSession(self.app, on_event=lambda e: self.bridge.voice_event.emit(e))
            self.app.handle_voice_text = lambda txt: self.app.agent.handle(txt, source="voice").text

            def _stream_voice(txt: str, on_sentence) -> str:
                def _ev(ev: dict) -> None:
                    if ev.get("type") == "sentence" and ev.get("content"):
                        on_sentence(ev["content"])

                return self.app.agent.handle(txt, source="voice", on_event=_ev, stream=True).text

            self.app.handle_voice_text_stream = _stream_voice
        return self.voice_controller

    def _start_voice(self) -> None:
        mode = self.voice_mode_combo.currentText()
        sess = self._ensure_voice_session()
        self.hw_indicators_changed.emit(True, None)

        def _run() -> None:
            try:
                sess.start(mode=mode)
            except Exception as exc:
                self.bridge.voice_event.emit({"type": "error", "message": str(exc)})
                self.hw_indicators_changed.emit(False, None)

        threading.Thread(target=_run, daemon=True).start()

    def _stop_voice(self) -> None:
        if self.voice_controller:
            self.voice_controller.stop()
        self.hw_indicators_changed.emit(False, None)

    def _poll_mic_level(self) -> None:
        if hasattr(self, "voice_level_bar"):
            lvl = 0
            if self.voice_controller and self.voice_controller.running:
                lvl = min(100, int(getattr(self.voice_controller, "mic_level", 0.0) * 180))
            self.voice_level_bar.setValue(lvl)

    def _stop_tts_ui(self) -> None:
        try:
            self._get_ui_tts().stop()
            if self.voice_controller:
                self.voice_controller.tts.stop()
        except Exception:
            pass

    def _ptt_pressed(self) -> None:
        import time

        if getattr(self, "_ptt_toggle_active", False):
            # Second click stops click-to-talk cleanly
            self._ptt_toggle_active = False
            self._ptt_stop()
            if hasattr(self, "ptt_btn"):
                self.ptt_btn.setText("Push-to-Talk (Hold / Click)")
            return
        self._ptt_press_ts = time.monotonic()
        self._ptt_start()
        if hasattr(self, "ptt_btn"):
            self.ptt_btn.setText("Listening... (Release or Click to Send)")

    def _ptt_released(self) -> None:
        import time

        held = time.monotonic() - getattr(self, "_ptt_press_ts", 0.0)
        if held < 0.45 or not (self.voice_controller and self.voice_controller.running):
            # Short click: stay listening until second click so models finish booting & speech isn't cut off
            self._ptt_toggle_active = True
            return
        self._ptt_toggle_active = False
        self._ptt_stop()
        if hasattr(self, "ptt_btn"):
            self.ptt_btn.setText("Push-to-Talk (Hold / Click)")

    def _ptt_start(self) -> None:
        try:
            sess = self._ensure_voice_session()
            if sess.running:
                sess.push_to_talk_start()
                self.hw_indicators_changed.emit(True, None)
                return
            self.voice_state_lbl.setText("loading voice models...")
            self.hw_indicators_changed.emit(True, None)

            def _boot() -> None:
                try:
                    sess.start(mode="ptt")
                    sess.push_to_talk_start()
                except Exception as exc:
                    self.bridge.voice_event.emit({"type": "error", "message": str(exc)})
                    self.hw_indicators_changed.emit(False, None)

            threading.Thread(target=_boot, name="jarvis-ptt-boot", daemon=True).start()
        except Exception as exc:
            self.bridge.voice_event.emit({"type": "error", "message": str(exc)})
            self.hw_indicators_changed.emit(False, None)

    def _ptt_stop(self) -> None:
        if self.voice_controller and self.voice_controller.running:
            threading.Thread(target=self.voice_controller.push_to_talk_stop, daemon=True).start()

    def _get_ui_tts(self):
        from ..audio.tts import TTSRouter, TtsConfig

        cfg = TtsConfig.from_dict(self.app.config.get("voice.tts"))
        cached = getattr(self, "_ui_tts", None)
        if cached is None or cached.config != cfg:
            cached = TTSRouter(cfg)
            self._ui_tts = cached
        return cached

    def _speak_test(self) -> None:
        text = self.tts_input.text().strip()
        if not text:
            return
        router = self._get_ui_tts()

        def _say() -> None:
            try:
                tamil_chars = sum(1 for ch in text if "\u0B80" <= ch <= "\u0BFF")
                router.speak(text, language="ta" if tamil_chars >= 3 else "")
            except Exception as exc:
                self.bridge.voice_event.emit({"type": "error", "message": f"TTS error: {exc}"})

        threading.Thread(target=_say, daemon=True).start()

    def _on_voice_event(self, ev: dict) -> None:
        kind = ev.get("type")
        if kind == "state":
            st = ev.get("state", "idle")
            self.voice_state_lbl.setText(st)
            self.orb_state_changed.emit(st if st in ("idle", "listening", "thinking", "speaking") else "listening")
        elif kind == "heard":
            heard = ev.get("text", "")
            self.voice_heard_lbl.setText(heard)
            if heard and hasattr(self, "chat_view"):
                self.chat_view.appendPlainText(f"\n[Voice] You > {heard}")
        elif kind == "reply":
            rep = ev.get("text", "")
            if rep and hasattr(self, "chat_view"):
                self.chat_view.appendPlainText(f"JARVIS > {rep}")
        elif kind == "error":
            self.voice_state_lbl.setText(f"error: {ev.get('message')}")
            self.hw_indicators_changed.emit(False, None)

    # ---- Tab 3: Tasks & Automations ----------------------------------------

    def _build_tasks_tab(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)

        rem_row = QHBoxLayout()
        self.rem_msg = QLineEdit()
        self.rem_msg.setPlaceholderText("Reminder / Alarm / Pomodoro message...")
        self.rem_when = QLineEdit()
        self.rem_when.setPlaceholderText("in 25 minutes / 07:00")
        rem_btn = QPushButton("Add Reminder")
        rem_btn.clicked.connect(self._add_reminder)
        rem_row.addWidget(self.rem_msg, 2)
        rem_row.addWidget(self.rem_when, 1)
        rem_row.addWidget(rem_btn)
        lay.addLayout(rem_row)

        todo_row = QHBoxLayout()
        self.todo_msg = QLineEdit()
        self.todo_msg.setPlaceholderText("Add a To-Do item...")
        todo_btn = QPushButton("Add To-Do")
        todo_btn.clicked.connect(self._add_todo)
        refresh_btn = QPushButton("Refresh Lists")
        refresh_btn.clicked.connect(self._refresh_tasks)
        todo_row.addWidget(self.todo_msg, 1)
        todo_row.addWidget(todo_btn)
        todo_row.addWidget(refresh_btn)
        lay.addLayout(todo_row)

        lists_row = QHBoxLayout()
        self.rem_list = QListWidget()
        self.todo_list_w = QListWidget()
        self.macro_list = QListWidget()
        lists_row.addWidget(self.rem_list)
        lists_row.addWidget(self.todo_list_w)
        lists_row.addWidget(self.macro_list)
        lay.addLayout(lists_row, 1)

        macro_row = QHBoxLayout()
        self.macro_name = QLineEdit()
        self.macro_name.setPlaceholderText("Macro name (e.g. Morning)")
        self.macro_trigger = QLineEdit()
        self.macro_trigger.setPlaceholderText("Say phrase (e.g. morning mode)")
        self.macro_steps = QLineEdit()
        self.macro_steps.setPlaceholderText('Steps JSON: [{"tool":"get_time","args":{}}]')
        add_m = QPushButton("Save Macro")
        run_m = QPushButton("Run Selected Macro")
        add_m.clicked.connect(self._save_macro)
        run_m.clicked.connect(self._run_selected_macro)
        macro_row.addWidget(self.macro_name)
        macro_row.addWidget(self.macro_trigger)
        macro_row.addWidget(self.macro_steps, 2)
        macro_row.addWidget(add_m)
        macro_row.addWidget(run_m)
        lay.addLayout(macro_row)

        self.tabs.addTab(w, "Tasks & Macros")
        self._refresh_tasks()

    def _add_reminder(self) -> None:
        if not self.rem_msg.text().strip():
            return
        out = self.app.registry.execute(
            "set_reminder",
            {"message": self.rem_msg.text().strip(), "when": self.rem_when.text().strip() or "in 10 minutes"},
            self.app.context,
        )
        if not out.ok:
            QMessageBox.warning(self, "Reminder Error", out.error or "Could not add reminder.")
            return
        self.rem_msg.clear()
        self._refresh_tasks()

    def _add_todo(self) -> None:
        if not self.todo_msg.text().strip():
            return
        out = self.app.registry.execute("todo_add", {"text": self.todo_msg.text().strip()}, self.app.context)
        if not out.ok:
            QMessageBox.warning(self, "To-Do Error", out.error or "Could not add task.")
            return
        self.todo_msg.clear()
        self._refresh_tasks()

    def _save_macro(self) -> None:
        try:
            steps = json.loads(self.macro_steps.text().strip() or "[]")
            self.app.context.extras["macros"].save(
                self.macro_name.text().strip(), self.macro_trigger.text().strip(), steps
            )
            self._refresh_tasks()
        except Exception as exc:
            QMessageBox.warning(self, "Macro Error", str(exc))

    def _run_selected_macro(self) -> None:
        item = self.macro_list.currentItem()
        if not item:
            return
        name = item.text().split(" | ", 1)[0]

        def _worker() -> None:
            out = self.app.registry.execute("run_macro", {"name": name}, self.app.context)
            self.bridge.alert_event.emit({
                "title": f"Macro: {name}",
                "message": f"Completed cleanly." if out.ok else f"Failed: {out.error}",
                "level": "info" if out.ok else "warning",
            })

        threading.Thread(target=_worker, name=f"jarvis-macro-{name}", daemon=True).start()

    def _refresh_tasks(self) -> None:
        self.rem_list.clear()
        for r in self.app.context.extras["scheduler"].list_reminders():
            self.rem_list.addItem(f"#{r['id']} [{r['due_local']}] {r['message']}")
        self.todo_list_w.clear()
        res = self.app.registry.execute("todo_list", {}, self.app.context)
        for t in (res.result or {}).get("todos", []):
            self.todo_list_w.addItem(f"#{t['id']} [{t['priority']}] {t['text']}")
        self.macro_list.clear()
        for m in self.app.context.extras["macros"].list():
            self.macro_list.addItem(f"{m['name']} | \"{m['trigger_phrase']}\" ({len(m['steps'])} steps)")

    # ---- Tab 4: Mail & Messages --------------------------------------------

    def _build_comms_tab(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        btns = QHBoxLayout()
        b_mail = QPushButton("Check Unread Emails")
        b_tg = QPushButton("Check Telegram")
        b_win = QPushButton("Read Windows Notifications")
        b_brief = QPushButton("Daily Briefing")
        b_mail.clicked.connect(lambda: self._run_tool_to_box("read_emails", {}, self.comms_out))
        b_tg.clicked.connect(lambda: self._run_tool_to_box("telegram_check", {}, self.comms_out))
        b_win.clicked.connect(lambda: self._run_tool_to_box("read_notifications", {}, self.comms_out))
        b_brief.clicked.connect(lambda: self._run_tool_to_box("daily_briefing", {}, self.comms_out))
        for b in (b_mail, b_tg, b_win, b_brief):
            btns.addWidget(b)
        lay.addLayout(btns)
        self.comms_out = QPlainTextEdit()
        self.comms_out.setReadOnly(True)
        lay.addWidget(self.comms_out, 1)
        self.tabs.addTab(w, "Mail & Messages")

    def _run_tool_to_box(self, name: str, args: dict, box: QPlainTextEdit) -> None:
        box.setPlainText(f"Running {name}...")

        def _worker() -> None:
            out = self.app.registry.execute(name, args, self.app.context)
            payload = json.dumps(out.result if out.ok else {"error": out.error}, indent=2, ensure_ascii=False)
            self.bridge.tool_output.emit(box, payload)

        threading.Thread(target=_worker, daemon=True).start()

    # ---- Tab 5: System Monitor ---------------------------------------------

    def _build_monitor_tab(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        btns = QHBoxLayout()
        b_rep = QPushButton("Full Performance Report")
        b_tmp = QPushButton("Scan %TEMP% Files")
        b_big = QPushButton("Find Files > 100 MB")
        b_ocr = QPushButton("OCR Read My Screen")
        b_rep.clicked.connect(lambda: self._run_tool_to_box("system_performance_report", {}, self.mon_out))
        b_tmp.clicked.connect(lambda: self._run_tool_to_box("scan_temp_files", {}, self.mon_out))
        b_big.clicked.connect(lambda: self._run_tool_to_box("find_large_files", {}, self.mon_out))
        b_ocr.clicked.connect(lambda: self._run_tool_to_box("ocr_screen", {}, self.mon_out))
        for b in (b_rep, b_tmp, b_big, b_ocr):
            btns.addWidget(b)
        lay.addLayout(btns)
        self.mon_out = QPlainTextEdit()
        self.mon_out.setReadOnly(True)
        lay.addWidget(self.mon_out, 1)
        self.tabs.addTab(w, "System Monitor")

    # ---- Tab 6: Gesture Control --------------------------------------------

    def _build_gesture_tab(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)
        top = QHBoxLayout()
        g_on = QPushButton("Start Hand Gestures")
        g_off = QPushButton("Stop Camera")
        g_off.setObjectName("DangerBtn")
        g_on.clicked.connect(self._gesture_start)
        g_off.clicked.connect(self._gesture_stop)
        self.sens_spin = QDoubleSpinBox()
        self.sens_spin.setRange(0.3, 3.0)
        self.sens_spin.setSingleStep(0.1)
        self.sens_spin.setValue(float(self.app.config.get("gestures.sensitivity", 1.4)))
        self.smooth_spin = QDoubleSpinBox()
        self.smooth_spin.setRange(0.05, 0.9)
        self.smooth_spin.setSingleStep(0.05)
        self.smooth_spin.setValue(float(self.app.config.get("gestures.smoothing", 0.45)))
        cal_btn = QPushButton("Apply Calibration")
        cal_btn.clicked.connect(self._gesture_calibrate)
        comfort_btn = QPushButton("Relaxed Wrist Preset")
        comfort_btn.clicked.connect(self._gesture_comfort_preset)
        top.addWidget(g_on)
        top.addWidget(g_off)
        top.addWidget(QLabel("Sensitivity:"))
        top.addWidget(self.sens_spin)
        top.addWidget(QLabel("Smoothing:"))
        top.addWidget(self.smooth_spin)
        top.addWidget(cal_btn)
        top.addWidget(comfort_btn)
        lay.addLayout(top)

        fix_row = QHBoxLayout()
        fix_cam_btn = QPushButton("Fix Camera Service (Admin)")
        cam_priv_btn = QPushButton("Open Camera Privacy")
        fix_cam_btn.clicked.connect(self._fix_camera_service_ui)
        cam_priv_btn.clicked.connect(lambda: self.app.registry.execute("open_permission_settings", {"area": "camera"}, self.app.context))
        fix_row.addWidget(fix_cam_btn)
        fix_row.addWidget(cam_priv_btn)
        fix_row.addStretch(1)
        lay.addLayout(fix_row)

        self.gesture_preview = QLabel("Webcam preview inactive. Index = move, Pinch = click/drag, 2-finger = scroll, Fist = pause.")
        self.gesture_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.gesture_preview.setMinimumHeight(300)
        lay.addWidget(self.gesture_preview, 1)
        self.tabs.addTab(w, "Gestures")

    def _fix_camera_service_ui(self) -> None:
        from ..core.os_permissions import is_frameserver_disabled, request_enable_frameserver

        if not is_frameserver_disabled():
            self.gesture_preview.setText("Windows Camera Frame Server is already enabled. Try clicking 'Start Hand Gestures'.")
            return
        res = request_enable_frameserver()
        if res.get("prompted"):
            self.gesture_preview.setText(
                "Requested Windows Admin permission (UAC) to enable FrameServer.\n"
                "Click 'Yes' on the Windows prompt, wait 2 seconds, then click 'Start Hand Gestures'."
            )
            QTimer.singleShot(
                2500,
                lambda: threading.Thread(
                    target=lambda: self.app.check_permissions(request_os_prompts=False, emit_alert=False),
                    name="jarvis-cam-recheck",
                    daemon=True,
                ).start(),
            )
        else:
            self.gesture_preview.setText(
                "UAC prompt was cancelled or unavailable. Right-click Terminal (Admin) and run:\n"
                "Set-Service -Name FrameServer -StartupType Manual; Start-Service FrameServer"
            )

    def _gesture_start(self) -> None:
        ctrl = self.app.context.extras["gesture"]
        ctrl.on_frame = lambda frame: self.bridge.gesture_frame.emit(frame)
        self.gesture_preview.setText("Starting camera & hand tracker...")
        status = ctrl.start(show_preview=False)
        err = getattr(ctrl, "last_error", "") or (status.get("error", "") if isinstance(status, dict) else "")
        if err:
            self._on_gesture_error({"message": err})

    def _gesture_stop(self) -> None:
        self.app.context.extras["gesture"].stop()
        self.hw_indicators_changed.emit(None, False)
        self.gesture_preview.setText("Camera released.")

    def _on_gesture_state(self, payload: dict) -> None:
        active = bool(payload.get("active", False))
        paused = bool(payload.get("paused", False))
        self.hw_indicators_changed.emit(None, active and not paused)
        if active and not paused:
            self.gesture_preview.setText("Camera active — awaiting frames...")
        elif not active:
            self.gesture_preview.setText("Camera stopped.")

    def _on_gesture_error(self, payload: dict) -> None:
        msg = str(payload.get("message", "Could not access webcam."))
        self.hw_indicators_changed.emit(None, False)
        if "privacy" in msg.lower() or "frameserver" in msg.lower():
            self.gesture_preview.setText(f"Camera error: {msg}")
        else:
            self.gesture_preview.setText(f"Camera error: {msg}\nCheck Windows Camera Privacy Settings.")

    def _gesture_calibrate(self) -> None:
        self.app.context.extras["gesture"].update_calibration(
            sensitivity=self.sens_spin.value(),
            smoothing=self.smooth_spin.value(),
        )

    def _gesture_comfort_preset(self) -> None:
        self.sens_spin.setValue(1.4)
        self.smooth_spin.setValue(0.45)
        self.app.context.extras["gesture"].update_calibration(
            sensitivity=1.4,
            smoothing=0.45,
            active_region=[0.30, 0.42, 0.72, 0.76],
        )
        self.gesture_preview.setText(
            "Relaxed Wrist Mode applied (rest elbow on desk, move wrist inside cyan box).\n"
            "Index = Move | Quick Pinch = Click | Hold Pinch = Drag | Fist = Pause | Palm = Resume."
        )

    def _on_gesture_frame(self, frame) -> None:
        try:
            import cv2

            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            h, w, ch = rgb.shape
            img = QImage(rgb.data, w, h, ch * w, QImage.Format.Format_RGB888)
            pix = QPixmap.fromImage(img).scaled(
                self.gesture_preview.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.FastTransformation,
            )
            self.gesture_preview.setPixmap(pix)
        except Exception:
            pass

    # ---- Tab 7: Android Phone ----------------------------------------------

    def _build_android_tab(self) -> None:
        w = QWidget()
        lay = QVBoxLayout(w)

        status_row = QHBoxLayout()
        self.adb_status_lbl = QLabel(f"ADB STATUS: {self.app.context.extras['android'].connection_state.upper()}")
        self.adb_status_lbl.setObjectName("TitleLabel")
        guide_btn = QPushButton("Wireless Pairing Guide")
        guide_btn.clicked.connect(self._show_adb_guide)
        reenable_btn = QPushButton("Re-enable ADB")
        reenable_btn.clicked.connect(lambda: self._run_tool_to_box("android_kill_switch", {"enable": True}, self.adb_out))
        status_row.addWidget(self.adb_status_lbl)
        status_row.addStretch(1)
        status_row.addWidget(guide_btn)
        status_row.addWidget(reenable_btn)
        lay.addLayout(status_row)

        conn_row = QHBoxLayout()
        self.adb_ip_in = QLineEdit(str(self.app.context.extras["android"].last_paired_ip or ""))
        self.adb_ip_in.setPlaceholderText("Wireless ADB IP:Port (e.g. 192.168.1.40:38491)")
        self.adb_code_in = QLineEdit()
        self.adb_code_in.setPlaceholderText("Pairing code (optional)")
        btn_conn = QPushButton("Connect")
        btn_pair = QPushButton("Pair")
        btn_kill = QPushButton("Android Kill Switch")
        btn_kill.setObjectName("DangerBtn")
        btn_conn.clicked.connect(lambda: self._run_tool_to_box("android_connect", {"ip_port": self.adb_ip_in.text().strip()}, self.adb_out))
        btn_pair.clicked.connect(lambda: self._run_tool_to_box("android_pair", {"ip_port": self.adb_ip_in.text().strip(), "pairing_code": self.adb_code_in.text().strip()}, self.adb_out))
        btn_kill.clicked.connect(lambda: self._run_tool_to_box("android_kill_switch", {"enable": False}, self.adb_out))
        conn_row.addWidget(self.adb_ip_in, 2)
        conn_row.addWidget(self.adb_code_in, 1)
        conn_row.addWidget(btn_conn)
        conn_row.addWidget(btn_pair)
        conn_row.addWidget(btn_kill)
        lay.addLayout(conn_row)

        act_row = QHBoxLayout()
        for label, tool_name, args in (
            ("Devices", "android_devices", {}),
            ("Phone Status", "android_status", {}),
            ("Notifications", "android_notifications", {}),
            ("Read Screen", "android_read_screen", {}),
            ("Screenshot", "android_screenshot", {}),
            ("Mirror (scrcpy)", "android_screen_mirror", {}),
            ("Find Phone", "android_find_phone", {}),
        ):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, tn=tool_name, a=args: self._run_tool_to_box(tn, a, self.adb_out))
            act_row.addWidget(b)
        lay.addLayout(act_row)

        act_row2 = QHBoxLayout()
        apk_btn = QPushButton("Install APK")
        apk_btn.clicked.connect(self._install_apk_ui)
        rec_start = QPushButton("Start Rec")
        rec_stop = QPushButton("Stop & Pull Rec")
        torch_btn = QPushButton("Flashlight On")
        hotspot_btn = QPushButton("Hotspot Settings")
        rec_start.clicked.connect(lambda: self._run_tool_to_box("android_screen_record", {"action": "start"}, self.adb_out))
        rec_stop.clicked.connect(lambda: self._run_tool_to_box("android_screen_record", {"action": "stop"}, self.adb_out))
        torch_btn.clicked.connect(lambda: self._run_tool_to_box("android_setting", {"setting": "flashlight", "value": "on"}, self.adb_out))
        hotspot_btn.clicked.connect(lambda: self._run_tool_to_box("android_setting", {"setting": "hotspot", "value": "on"}, self.adb_out))
        for b in (apk_btn, rec_start, rec_stop, torch_btn, hotspot_btn):
            act_row2.addWidget(b)
        lay.addLayout(act_row2)

        self.adb_out = QPlainTextEdit()
        self.adb_out.setReadOnly(True)
        lay.addWidget(self.adb_out, 1)
        self.tabs.addTab(w, "Android Phone")

    def _show_adb_guide(self) -> None:
        QMessageBox.information(
            self,
            "Android Wireless Debugging Guide",
            "1. Open Phone Settings -> Developer Options -> Enable Wireless Debugging.\n"
            "2. Tap 'Pair device with pairing code' -> enter that IP:Port + 6-digit code here and click Pair.\n"
            "3. Then enter the main Wireless Debugging IP:Port shown on the screen and click Connect.",
        )

    def _install_apk_ui(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Select Android APK", "", "APK Files (*.apk)")
        if path:
            self._run_tool_to_box("android_install_apk", {"apk_path": path}, self.adb_out)

    def _on_android_event(self, payload: dict) -> None:
        state = str(payload.get("state") or ("connected" if payload.get("connected") else "disconnected")).upper()
        if hasattr(self, "adb_status_lbl"):
            self.adb_status_lbl.setText(f"ADB STATUS: {state}")

    # ---- Tab 8: Memory, Log & Settings -------------------------------------

    def _build_settings_tab(self) -> None:
        w = QWidget()
        lay = QHBoxLayout(w)

        left = QVBoxLayout()
        left.addWidget(QLabel("Action Log & Memories"))
        self.log_table = QTableWidget(0, 4)
        self.log_table.setHorizontalHeaderLabels(["ID", "Tool", "Status", "Risk"])
        self.log_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        left.addWidget(self.log_table, 1)
        l_btns = QHBoxLayout()
        ref_log = QPushButton("Refresh Log")
        undo_btn = QPushButton("Undo Last File Action")
        perm_btn = QPushButton("Check OS Permissions")
        ref_log.clicked.connect(self._refresh_log)
        undo_btn.clicked.connect(self._undo_last_action_ui)
        perm_btn.clicked.connect(self._check_os_permissions_popup)
        l_btns.addWidget(ref_log)
        l_btns.addWidget(undo_btn)
        l_btns.addWidget(perm_btn)
        left.addLayout(l_btns)

        mem_row = QHBoxLayout()
        self.mem_input = QLineEdit()
        self.mem_input.setPlaceholderText("Add memory (e.g. My favorite editor is VS Code)")
        mem_add = QPushButton("Add Memory")
        mem_del = QPushButton("Forget Selected")
        mem_add.clicked.connect(self._add_memory_ui)
        mem_del.clicked.connect(self._forget_memory_ui)
        mem_row.addWidget(self.mem_input, 1)
        mem_row.addWidget(mem_add)
        mem_row.addWidget(mem_del)
        left.addLayout(mem_row)

        self.mem_list = QListWidget()
        self.mem_list.setMaximumHeight(130)
        left.addWidget(self.mem_list)

        right_container = QWidget()
        right = QFormLayout(right_container)
        self.set_name = QLineEdit(str(self.app.config.get("assistant.name", "JARVIS")))
        self.set_mode = QComboBox()
        self.set_mode.addItems(["friend", "professional", "silent"])
        self.set_mode.setCurrentText(str(self.app.config.get("assistant.mode", "friend")))
        self.set_lang = QComboBox()
        self.set_lang.addItems(["en", "ta", "mixed"])
        self.set_lang.setCurrentText(str(self.app.config.get("assistant.language", "en")))
        self.set_wake_word = QLineEdit(str(self.app.config.get("voice.wake.word", "hey_jarvis")))
        self.set_wake_replies = QLineEdit(", ".join(self.app.config.get("voice.wake_replies") or ["Yes boss"]))
        self.set_natural_voice = QComboBox()
        self.set_natural_voice.setEditable(True)
        self.set_natural_voice.addItems([
            "en-GB-RyanNeural",
            "en-GB-ThomasNeural",
            "en-IN-PrabhatNeural",
            "en-US-AndrewMultilingualNeural",
            "ta-IN-ValluvarNeural",
        ])
        self.set_natural_voice.setCurrentText(str(self.app.config.get("voice.tts.english_voice", "en-GB-RyanNeural")))
        self.set_tts_voice = QLineEdit(str(self.app.config.get("voice.tts.voice", "en_GB-alan-medium")))
        self.set_tts_speed = QDoubleSpinBox()
        self.set_tts_speed.setRange(0.5, 2.0)
        self.set_tts_speed.setSingleStep(0.1)
        self.set_tts_speed.setValue(float(self.app.config.get("voice.tts.speed", 1.0)))

        self.set_theme = QComboBox()
        self.set_theme.addItems(["cyan", "emerald", "amber", "crimson"])
        self.set_theme.setCurrentText(str(self.app.config.get("ui.theme", "cyan")))
        self.set_dark = QCheckBox("Dark Hologram Mode")
        self.set_dark.setChecked(bool(self.app.config.get("ui.dark_mode", True)))
        self.set_orb_size = QSpinBox()
        self.set_orb_size.setRange(48, 140)
        self.set_orb_size.setValue(int(self.app.config.get("ui.orb_size", 76)))
        self.set_font = QLineEdit(str(self.app.config.get("ui.font_family", "Consolas")))

        self.set_brain_provider = QComboBox()
        self.set_brain_provider.addItems(["hybrid", "cloud", "ollama"])
        self.set_brain_provider.setCurrentText(str(self.app.config.get("brain.provider", "hybrid")))

        self.set_cloud_provider = QComboBox()
        self.set_cloud_provider.addItems(["gemini", "groq", "openrouter", "openai", "custom"])
        self.set_cloud_provider.setCurrentText(str(self.app.config.get("brain.cloud.provider", "gemini")))
        self.set_cloud_provider.currentTextChanged.connect(self._on_cloud_preset_changed)

        self.set_cloud_model = QLineEdit(str(self.app.config.get("brain.cloud.model", "gemini-2.5-flash")))
        self.set_cloud_url = QLineEdit(str(self.app.config.get("brain.cloud.base_url", "")))
        self.set_cloud_url.setPlaceholderText("Leave empty for preset endpoint")

        self.set_cloud_key = QLineEdit()
        self.set_cloud_key.setEchoMode(QLineEdit.EchoMode.Password)
        secrets = self.app.context.extras.get("secrets")
        cur_cp = self.set_cloud_provider.currentText()
        has_saved_key = bool(
            secrets and (secrets.get_secret(f"cloud_api_key_{cur_cp}") or secrets.get_secret("cloud_api_key"))
        )
        self.set_cloud_key.setPlaceholderText(
            "Saved in Windows Credential Manager (enter to replace)" if has_saved_key else "Paste free Gemini / Groq / OpenAI key..."
        )
        cloud_test_btn = QPushButton("Test AI Connection")
        cloud_test_btn.clicked.connect(self._test_cloud_ai)
        self.cloud_status_lbl = QLabel(
            f"Active backend: {getattr(self.app.llm, 'badge_text', self.app.llm.model)}"
        )
        self.cloud_status_lbl.setWordWrap(True)

        self.set_model = QLineEdit(str(self.app.config.get("brain.model", "qwen2.5:1.5b")))
        self.set_temp = QDoubleSpinBox()
        self.set_temp.setRange(0.0, 1.5)
        self.set_temp.setSingleStep(0.05)
        self.set_temp.setValue(float(self.app.config.get("brain.temperature", 0.2)))
        self.set_ctx = QSpinBox()
        self.set_ctx.setRange(2048, 32768)
        self.set_ctx.setSingleStep(1024)
        self.set_ctx.setValue(int(self.app.config.get("brain.num_ctx", 2048)))
        self.set_think = QCheckBox("Enable Qwen3 Deep Think")
        self.set_think.setChecked(bool(self.app.config.get("brain.think", False)))
        self.set_perf = QCheckBox("Performance Mode (low GPU HUD)")
        self.set_perf.setChecked(bool(self.app.config.get("ui.performance_mode", False)))
        self.set_spoken_alerts = QCheckBox("Speak Alerts Aloud (TTS)")
        self.set_spoken_alerts.setChecked(bool(self.app.config.get("alerts.spoken_enabled", True)))
        self.set_bat_thresh = QLineEdit(",".join(str(x) for x in (self.app.config.get("alerts.battery_thresholds") or [20, 10, 5])))
        self.set_disk_gb = QDoubleSpinBox()
        self.set_disk_gb.setRange(1.0, 500.0)
        self.set_disk_gb.setValue(float(self.app.config.get("alerts.disk_low_gb", 10.0)))
        self.set_quiet = QCheckBox("Enable Quiet Hours")
        self.set_quiet.setChecked(bool(self.app.config.get("alerts.quiet_hours_enabled", False)))
        self.set_quiet_start = QLineEdit(str(self.app.config.get("alerts.quiet_start", "23:00")))
        self.set_quiet_end = QLineEdit(str(self.app.config.get("alerts.quiet_end", "07:00")))
        self.set_email_auto = QCheckBox("Auto-Check Unread Email")
        self.set_email_auto.setChecked(bool(self.app.config.get("comms.email.auto_check", False)))
        self.set_perm_allow = QLineEdit(", ".join(self.app.config.get("permissions.allow") or []))
        self.set_perm_deny = QLineEdit(", ".join(self.app.config.get("permissions.deny") or []))
        self.set_startup = QCheckBox("Start JARVIS with Windows")
        self.set_startup.setChecked(bool(self.app.config.get("ui.start_with_windows", False)))

        save_btn = QPushButton("Save & Apply Settings")
        save_btn.clicked.connect(self._apply_settings)
        exp_btn = QPushButton("Export Bundle")
        imp_btn = QPushButton("Import Bundle")
        wiz_btn = QPushButton("Run Setup Wizard")
        exp_btn.clicked.connect(self._export_bundle)
        imp_btn.clicked.connect(self._import_bundle)
        if self.on_open_wizard:
            wiz_btn.clicked.connect(self.on_open_wizard)

        right.addRow("Assistant Name:", self.set_name)
        right.addRow("Persona Mode:", self.set_mode)
        right.addRow("Language:", self.set_lang)
        right.addRow("Wake Word:", self.set_wake_word)
        right.addRow("Wake Replies:", self.set_wake_replies)
        right.addRow("JARVIS Voice (Online):", self.set_natural_voice)
        right.addRow("Offline Piper Voice:", self.set_tts_voice)
        right.addRow("TTS Speed:", self.set_tts_speed)
        right.addRow("HUD Theme:", self.set_theme)
        right.addRow("Font Family:", self.set_font)
        right.addRow("Orb Size:", self.set_orb_size)
        right.addRow("", self.set_dark)
        right.addRow("", self.set_perf)
        right.addRow("AI Brain Mode:", self.set_brain_provider)
        right.addRow("Cloud Provider:", self.set_cloud_provider)
        right.addRow("Cloud Model:", self.set_cloud_model)
        right.addRow("Cloud Endpoint:", self.set_cloud_url)
        right.addRow("Cloud API Key:", self.set_cloud_key)
        right.addRow(cloud_test_btn, self.cloud_status_lbl)
        right.addRow("Local Fallback Model:", self.set_model)
        right.addRow("Temperature:", self.set_temp)
        right.addRow("Context Size:", self.set_ctx)
        right.addRow("", self.set_think)
        right.addRow("", self.set_spoken_alerts)
        right.addRow("Battery Alert %:", self.set_bat_thresh)
        right.addRow("Disk Low (GB):", self.set_disk_gb)
        right.addRow("", self.set_quiet)
        right.addRow("Quiet Start:", self.set_quiet_start)
        right.addRow("Quiet End:", self.set_quiet_end)
        right.addRow("", self.set_email_auto)
        right.addRow("Allow Tools:", self.set_perm_allow)
        right.addRow("Deny Tools:", self.set_perm_deny)
        right.addRow("", self.set_startup)
        right.addRow(save_btn)
        right.addRow(exp_btn, imp_btn)
        right.addRow(wiz_btn)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(right_container)
        lay.addLayout(left, 3)
        lay.addWidget(scroll, 2)
        self.tabs.addTab(w, "Log & Settings")
        self._refresh_log()

    def _refresh_log(self) -> None:
        rows = self.app.actionlog.recent(limit=30)
        self.log_table.setRowCount(len(rows))
        for idx, rec in enumerate(rows):
            self.log_table.setItem(idx, 0, QTableWidgetItem(str(rec.id)))
            self.log_table.setItem(idx, 1, QTableWidgetItem(rec.tool))
            self.log_table.setItem(idx, 2, QTableWidgetItem(rec.status))
            self.log_table.setItem(idx, 3, QTableWidgetItem(rec.risk or ""))
        if hasattr(self, "mem_list"):
            self.mem_list.clear()
            for m in self.app.memory.list(limit=30):
                self.mem_list.addItem(f"#{m['id']} [{m['kind']}] {m['text']}")

    def _add_memory_ui(self) -> None:
        txt = self.mem_input.text().strip()
        if not txt:
            return
        self.app.memory.add(txt)
        self.mem_input.clear()
        self._refresh_log()

    def _forget_memory_ui(self) -> None:
        item = self.mem_list.currentItem()
        if not item:
            return
        head = item.text().split(" ", 1)[0].lstrip("#")
        if head.isdigit():
            self.app.memory.remove(int(head))
            self._refresh_log()

    def _apply_settings(self) -> None:
        theme = self.set_theme.currentText()
        perf = self.set_perf.isChecked()
        dark = self.set_dark.isChecked()
        font = self.set_font.text().strip() or "Consolas"
        orb_sz = self.set_orb_size.value()
        cfg = self.app.config
        cfg.set("assistant.name", self.set_name.text().strip() or "JARVIS")
        cfg.set("assistant.mode", self.set_mode.currentText())
        cfg.set("assistant.language", self.set_lang.currentText())
        cfg.set("voice.wake.word", self.set_wake_word.text().strip() or "hey_jarvis")
        cfg.set("voice.wake_replies", [s.strip() for s in self.set_wake_replies.text().split(",") if s.strip()] or ["Yes boss"])
        cfg.set("voice.tts.english_voice", self.set_natural_voice.currentText().strip() or "en-GB-RyanNeural")
        cfg.set("voice.tts.voice", self.set_tts_voice.text().strip() or "en_GB-alan-medium")
        cfg.set("voice.tts.speed", self.set_tts_speed.value())
        self._ui_tts = None
        cfg.set("ui.theme", theme)
        cfg.set("ui.dark_mode", dark)
        cfg.set("ui.orb_size", orb_sz)
        cfg.set("ui.font_family", font)
        cfg.set("ui.performance_mode", perf)
        cfg.set("ui.speak_chat_replies", getattr(self, "chat_speak_chk", None).isChecked() if hasattr(self, "chat_speak_chk") else True)
        cfg.set("brain.provider", self.set_brain_provider.currentText())
        c_prov = self.set_cloud_provider.currentText()
        cfg.set("brain.cloud.provider", c_prov)
        cfg.set("brain.cloud.model", self.set_cloud_model.text().strip() or "gemini-2.5-flash")
        cfg.set("brain.cloud.base_url", self.set_cloud_url.text().strip())
        c_key = self.set_cloud_key.text().strip()
        secrets = self.app.context.extras.get("secrets")
        if c_key and secrets is not None:
            secrets.set_secret(f"cloud_api_key_{c_prov}", c_key)
            secrets.set_secret("cloud_api_key", c_key)
            self.set_cloud_key.clear()
            self.set_cloud_key.setPlaceholderText("Saved in Windows Credential Manager (enter to replace)")

        cfg.set("brain.model", self.set_model.text().strip() or "qwen2.5:1.5b")
        cfg.set("brain.temperature", self.set_temp.value())
        cfg.set("brain.num_ctx", self.set_ctx.value())
        cfg.set("brain.think", self.set_think.isChecked())
        cfg.set("alerts.spoken_enabled", self.set_spoken_alerts.isChecked())
        try:
            cfg.set("alerts.battery_thresholds", [int(x.strip()) for x in self.set_bat_thresh.text().split(",") if x.strip().isdigit()])
        except Exception:
            pass
        cfg.set("alerts.disk_low_gb", self.set_disk_gb.value())
        cfg.set("alerts.quiet_hours_enabled", self.set_quiet.isChecked())
        cfg.set("alerts.quiet_start", self.set_quiet_start.text().strip() or "23:00")
        cfg.set("alerts.quiet_end", self.set_quiet_end.text().strip() or "07:00")
        cfg.set("comms.email.auto_check", self.set_email_auto.isChecked())
        cfg.set("permissions.allow", [s.strip() for s in self.set_perm_allow.text().split(",") if s.strip()])
        cfg.set("permissions.deny", [s.strip() for s in self.set_perm_deny.text().split(",") if s.strip()])
        startup_on = self.set_startup.isChecked()
        cfg.set("ui.start_with_windows", startup_on)
        self._apply_windows_startup(startup_on)

        self._hot_swap_llm()
        self.header_title.setText(f"{cfg.get('assistant.name', 'JARVIS')} // HOLOGRAM HUD")
        self.model_badge.setText(f"LLM: {getattr(self.app.llm, 'badge_text', self.app.llm.model)}")
        if hasattr(self, "cloud_status_lbl"):
            self.cloud_status_lbl.setText(f"Active backend: {getattr(self.app.llm, 'badge_text', self.app.llm.model)}")
        self.setStyleSheet(build_stylesheet(theme, font, dark_mode=dark))
        self.shell.set_options(theme, perf)
        self.orb_style_changed.emit(theme, perf, orb_sz)
        try:
            cfg.save()
        except Exception:
            pass

    def _on_cloud_preset_changed(self, provider: str) -> None:
        from ..brain.llm import CLOUD_PROVIDER_PRESETS

        preset = CLOUD_PROVIDER_PRESETS.get((provider or "").lower())
        if preset and hasattr(self, "set_cloud_model"):
            self.set_cloud_model.setText(preset["default_model"])
            if (provider or "").lower() != "custom" and hasattr(self, "set_cloud_url"):
                self.set_cloud_url.clear()

    def _hot_swap_llm(self) -> None:
        if getattr(self.app.llm, "model", "") == "mock-brain" or self.app.config.get("brain.dry_run", False):
            return
        from ..brain.llm import build_llm

        new_llm = build_llm(
            self.app.config,
            mock=False,
            secrets=self.app.context.extras.get("secrets"),
            connectivity=self.app.context.extras.get("connectivity"),
        )
        self.app.llm = new_llm
        self.app.agent.llm = new_llm
        self.app.agent.router._available_models_fn = getattr(new_llm, "list_models", None)

    def _test_cloud_ai(self) -> None:
        import time as _t
        from ..brain.llm import CloudLLM

        prov = self.set_cloud_provider.currentText()
        model = self.set_cloud_model.text().strip()
        url = self.set_cloud_url.text().strip()
        key = self.set_cloud_key.text().strip()
        secrets = self.app.context.extras.get("secrets")
        if key and secrets is not None:
            secrets.set_secret(f"cloud_api_key_{prov}", key)
            secrets.set_secret("cloud_api_key", key)
        if hasattr(self, "cloud_status_lbl"):
            self.cloud_status_lbl.setText(f"Testing {prov} ({model})...")

        def _probe() -> None:
            t0 = _t.perf_counter()
            try:
                client = CloudLLM(
                    provider=prov,
                    model=model,
                    base_url=url,
                    api_key=key,
                    secrets=secrets,
                    max_output_tokens=64,
                    request_timeout=20,
                )
                res = client.chat([{"role": "user", "content": "Reply with 'Cloud AI online.' only."}])
                ms = int((_t.perf_counter() - t0) * 1000)
                self.bridge.ai_test_result.emit(f"PASS ({ms} ms): {res.model} -> {res.content[:60]}")
            except Exception as exc:
                self.bridge.ai_test_result.emit(f"FAIL: {exc}")

        threading.Thread(target=_probe, name="jarvis-cloud-test", daemon=True).start()

    @staticmethod
    def _apply_windows_startup(enabled: bool) -> None:
        import sys

        startup_dir = os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup")
        bat_path = os.path.join(startup_dir, "JARVIS.bat")
        if enabled:
            os.makedirs(startup_dir, exist_ok=True)
            if getattr(sys, "frozen", False):
                cmd = f'start "" "{sys.executable}"'
            else:
                exe_dir = os.path.dirname(sys.executable)
                pythonw = os.path.join(exe_dir, "pythonw.exe")
                launcher = pythonw if os.path.isfile(pythonw) else sys.executable
                app_py = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "jarvis_app.py"))
                cmd = f'start "" "{launcher}" "{app_py}"'
            with open(bat_path, "w", encoding="utf-8") as fh:
                fh.write(f"@echo off\n{cmd}\n")
        elif os.path.isfile(bat_path):
            try:
                os.remove(bat_path)
            except OSError:
                pass

    def _export_bundle(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export JARVIS Bundle", "jarvis_backup.json", "JSON (*.json)")
        if path:
            self.app.registry.execute("export_jarvis_config", {"path": path}, self.app.context)

    def _import_bundle(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import JARVIS Bundle", "", "JSON (*.json)")
        if path:
            self.app.registry.execute("import_jarvis_config", {"path": path}, self.app.context)

    # ---- Alerts & Kill Switch ----------------------------------------------

    def _reset_orb_idle(self) -> None:
        try:
            self.orb_state_changed.emit("idle")
        except RuntimeError:
            pass

    def _check_os_permissions_popup(self) -> None:
        import threading

        def _worker() -> None:
            try:
                out = self.app.registry.execute(
                    "check_os_permissions",
                    {"probe_camera": False},
                    self.app.context,
                )
                if not out.ok:
                    raise RuntimeError(out.error or "Unknown tool error")
                res = out.result if isinstance(out.result, dict) else {}
                checks = res.get("checks", [])
                passed = sum(1 for c in checks if c.get("ok"))
                total = len(checks)
                bad = [f"{c['name']}: {c['detail']}" for c in checks if not c.get("ok")]
                summary = f"OS Self-Check: {passed}/{total} checks OK."
                if bad:
                    summary += "\n" + "\n".join(bad[:4])
                self.bridge.alert_event.emit({
                    "title": "JARVIS OS Permissions",
                    "message": summary,
                    "level": "warning" if any(not c.get("optional") and not c.get("ok") for c in checks) else "info",
                })
            except Exception as exc:
                self.bridge.alert_event.emit({
                    "title": "JARVIS OS Permissions",
                    "message": f"Check failed: {exc}",
                    "level": "error",
                })

        threading.Thread(target=_worker, name="jarvis-ui-perm-check", daemon=True).start()

    def _undo_last_action_ui(self) -> None:
        def _worker() -> None:
            out = self.app.registry.execute("undo_last_action", {}, self.app.context)
            self.bridge.alert_event.emit({
                "title": "Undo Action",
                "message": json.dumps(out.result, ensure_ascii=False) if out.ok else (out.error or "Nothing to undo."),
                "level": "info" if out.ok else "warning",
            })

        threading.Thread(target=_worker, name="jarvis-undo", daemon=True).start()
        QTimer.singleShot(400, self._refresh_log)

    def _on_alert_event(self, payload: dict) -> None:
        self.orb_state_changed.emit("alert")
        QTimer.singleShot(5500, self._reset_orb_idle)
        if payload.get("quiet"):
            return
        title = str(payload.get("title", "JARVIS Alert"))
        msg = str(payload.get("message", ""))
        toast = AlertToast(
            title,
            msg,
            theme=str(self.app.config.get("ui.theme", "cyan")),
            level=str(payload.get("level", "info")),
        )
        toast.show()
        self._active_toasts = [t for t in self._active_toasts if t.isVisible()] + [toast]
        self._play_hud_cue()
        if self.app.config.get("alerts.spoken_enabled", True) and msg:
            def _speak_alert() -> None:
                try:
                    self._get_ui_tts().speak(f"{title}. {msg}")
                except Exception:
                    pass

            threading.Thread(target=_speak_alert, daemon=True).start()

    def emergency_kill_switch(self) -> None:
        self._chat_gen = getattr(self, "_chat_gen", 0) + 1
        self._stop_voice()
        self._gesture_stop()
        try:
            self._get_ui_tts().stop()
        except Exception:
            pass
        self.app.context.extras["android"].kill_switch(enable_control=False)
        tracker = self.app.context.extras.get("processes")
        if tracker is not None:
            try:
                tracker.cleanup_all()
            except Exception:
                pass
        self.orb_state_changed.emit("idle")
        self.chat_view.appendPlainText("[KILL SWITCH] Mic, webcam gestures, audio, child processes, and Android ADB stopped.")

    def _play_hud_cue(self) -> None:
        if not self.app.config.get("ui.hud_sounds", True) or self.app.config.get("ui.performance_mode", False):
            return
        if os.environ.get("QT_QPA_PLATFORM", "").lower() == "offscreen":
            return
        try:
            import winsound

            threading.Thread(target=lambda: winsound.Beep(880, 75), daemon=True).start()
        except Exception:
            pass

    # ---- Frameless Window Dragging -----------------------------------------

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < 56:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        self._drag_pos = None
