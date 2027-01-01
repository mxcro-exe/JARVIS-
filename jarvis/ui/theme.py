"""Hologram UI themes, color tokens, and QSS generator."""
from __future__ import annotations

THEMES = {
    "cyan": {
        "accent": "#00E5FF",
        "accent_dim": "#0088AA",
        "bg": "rgba(8, 18, 30, 228)",
        "card": "rgba(12, 28, 46, 205)",
        "border": "rgba(0, 229, 255, 115)",
        "text": "#E4F8FF",
        "muted": "#7FB3C8",
        "danger": "#FF4D6D",
        "warn": "#FFB703",
        "ok": "#06D6A0",
    },
    "emerald": {
        "accent": "#00F5A0",
        "accent_dim": "#009966",
        "bg": "rgba(8, 24, 20, 228)",
        "card": "rgba(12, 36, 30, 205)",
        "border": "rgba(0, 245, 160, 115)",
        "text": "#E6FFF6",
        "muted": "#80CBB2",
        "danger": "#FF4D6D",
        "warn": "#FFB703",
        "ok": "#00F5A0",
    },
    "amber": {
        "accent": "#FFB703",
        "accent_dim": "#B57B00",
        "bg": "rgba(24, 18, 8, 228)",
        "card": "rgba(38, 28, 12, 205)",
        "border": "rgba(255, 183, 3, 120)",
        "text": "#FFF6DE",
        "muted": "#CCB27E",
        "danger": "#FF4D6D",
        "warn": "#FFB703",
        "ok": "#06D6A0",
    },
    "crimson": {
        "accent": "#FF4D6D",
        "accent_dim": "#A8243C",
        "bg": "rgba(24, 10, 16, 228)",
        "card": "rgba(38, 14, 24, 205)",
        "border": "rgba(255, 77, 109, 120)",
        "text": "#FFE8EE",
        "muted": "#C98B98",
        "danger": "#FF4D6D",
        "warn": "#FFB703",
        "ok": "#06D6A0",
    },
}


def get_palette(theme_name: str = "cyan", dark_mode: bool = True) -> dict[str, str]:
    pal = dict(THEMES.get(theme_name, THEMES["cyan"]))
    if not dark_mode:
        pal["bg"] = "rgba(236, 245, 250, 238)"
        pal["card"] = "rgba(250, 253, 255, 225)"
        pal["text"] = "#0B2233"
        pal["muted"] = "#45687A"
    return pal


def build_stylesheet(theme_name: str = "cyan", font_family: str = "Consolas", dark_mode: bool = True) -> str:
    p = get_palette(theme_name, dark_mode=dark_mode)
    return f"""
    QWidget {{
        color: {p['text']};
        font-family: "{font_family}", "Segoe UI", monospace;
        font-size: 12px;
    }}
    QFrame#HoloShell, QDialog {{
        background-color: {p['bg']};
        border: 1.5px solid {p['border']};
        border-radius: 14px;
    }}
    QFrame#HoloCard {{
        background-color: {p['card']};
        border: 1px solid {p['border']};
        border-radius: 10px;
    }}
    QLabel#TitleLabel {{
        color: {p['accent']};
        font-size: 16px;
        font-weight: bold;
        letter-spacing: 2px;
    }}
    QLabel#MutedLabel {{
        color: {p['muted']};
        font-size: 11px;
    }}
    QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
        background-color: rgba(4, 12, 22, 180);
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 5px 8px;
        color: {p['text']};
        selection-background-color: {p['accent_dim']};
    }}
    QPushButton {{
        background-color: rgba(0, 150, 190, 45);
        border: 1px solid {p['border']};
        border-radius: 6px;
        padding: 6px 12px;
        color: {p['text']};
        font-weight: bold;
    }}
    QPushButton:hover {{
        background-color: rgba(0, 229, 255, 85);
        border-color: {p['accent']};
    }}
    QPushButton#DangerBtn {{
        background-color: rgba(255, 77, 109, 55);
        border: 1px solid {p['danger']};
    }}
    QPushButton#DangerBtn:hover {{
        background-color: rgba(255, 77, 109, 115);
    }}
    QTabWidget::pane {{
        border: 1px solid {p['border']};
        border-radius: 8px;
        background-color: rgba(6, 15, 26, 150);
    }}
    QTabBar::tab {{
        background-color: rgba(10, 24, 38, 170);
        border: 1px solid {p['border']};
        border-bottom: none;
        padding: 7px 12px;
        margin-right: 2px;
        border-top-left-radius: 6px;
        border-top-right-radius: 6px;
        color: {p['muted']};
    }}
    QTabBar::tab:selected {{
        background-color: rgba(0, 229, 255, 55);
        color: {p['accent']};
        font-weight: bold;
    }}
    QProgressBar {{
        border: 1px solid {p['border']};
        border-radius: 5px;
        text-align: center;
        background-color: rgba(5, 12, 20, 180);
    }}
    QProgressBar::chunk {{
        background-color: {p['accent']};
        border-radius: 4px;
    }}
    QTableWidget, QListWidget {{
        background-color: rgba(4, 12, 22, 170);
        border: 1px solid {p['border']};
        border-radius: 6px;
        gridline-color: {p['border']};
    }}
    """
