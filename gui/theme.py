"""Enterprise dark theme palette, QSS stylesheet, and SVG logo helper."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer


COLORS = {
    "bg_charcoal": "#11161D",
    "bg_card": "#1B222C",
    "bg_elevated": "#232C38",
    "border": "#2E3948",
    "primary_lime": "#22C55E",
    "primary_lime_hover": "#16A34A",
    "secondary_blue": "#3B82F6",
    "secondary_blue_hover": "#2563EB",
    "warning_orange": "#F59E0B",
    "error_red": "#EF4444",
    "text_white": "#F3F4F6",
    "text_grey": "#9CA3AF",
    "text_muted": "#6B7280",
}


APP_STYLESHEET = f"""
QMainWindow, QWidget {{
    background-color: {COLORS['bg_charcoal']};
    color: {COLORS['text_white']};
    font-family: "Segoe UI", "Inter", "Helvetica Neue", sans-serif;
    font-size: 13px;
}}

QFrame#Card, QGroupBox {{
    background-color: {COLORS['bg_card']};
    border: 1px solid {COLORS['border']};
    border-radius: 10px;
}}

QGroupBox {{
    margin-top: 12px;
    padding: 12px;
    font-weight: 600;
    color: {COLORS['text_white']};
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: {COLORS['primary_lime']};
}}

QTabWidget::pane {{
    border: 1px solid {COLORS['border']};
    background-color: {COLORS['bg_charcoal']};
    border-radius: 8px;
}}

QTabBar::tab {{
    background-color: {COLORS['bg_card']};
    color: {COLORS['text_grey']};
    padding: 10px 20px;
    margin-right: 4px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
    border: 1px solid {COLORS['border']};
    font-weight: 600;
}}

QTabBar::tab:selected {{
    background-color: {COLORS['bg_elevated']};
    color: {COLORS['primary_lime']};
    border-bottom: 2px solid {COLORS['primary_lime']};
}}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit, QPlainTextEdit {{
    background-color: {COLORS['bg_elevated']};
    color: {COLORS['text_white']};
    border: 1px solid {COLORS['border']};
    border-radius: 6px;
    padding: 6px 10px;
}}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border: 1px solid {COLORS['secondary_blue']};
}}

QPushButton {{
    background-color: {COLORS['bg_elevated']};
    color: {COLORS['text_white']};
    border: 1px solid {COLORS['border']};
    border-radius: 6px;
    padding: 8px 14px;
    font-weight: 600;
}}

QPushButton:hover {{
    background-color: #2D3746;
}}

QPushButton:disabled {{
    background-color: #181D24;
    color: {COLORS['text_muted']};
    border-color: #222933;
}}

QPushButton#PrimaryBtn {{
    background-color: {COLORS['primary_lime']};
    color: #08120B;
    border: none;
}}

QPushButton#PrimaryBtn:hover {{
    background-color: {COLORS['primary_lime_hover']};
}}

QPushButton#SecondaryBtn {{
    background-color: {COLORS['secondary_blue']};
    color: #FFFFFF;
    border: none;
}}

QPushButton#SecondaryBtn:hover {{
    background-color: {COLORS['secondary_blue_hover']};
}}

QPushButton#WarningBtn {{
    background-color: {COLORS['warning_orange']};
    color: #111827;
    border: none;
}}

QPushButton#DangerBtn {{
    background-color: {COLORS['error_red']};
    color: #FFFFFF;
    border: none;
}}

QTableWidget {{
    background-color: {COLORS['bg_card']};
    alternate-background-color: {COLORS['bg_elevated']};
    color: {COLORS['text_white']};
    gridline-color: {COLORS['border']};
    border: 1px solid {COLORS['border']};
    border-radius: 6px;
}}

QHeaderView::section {{
    background-color: {COLORS['bg_elevated']};
    color: {COLORS['text_white']};
    padding: 6px;
    border: none;
    border-right: 1px solid {COLORS['border']};
    border-bottom: 1px solid {COLORS['border']};
    font-weight: 600;
}}

QScrollBar:vertical {{
    background: {COLORS['bg_charcoal']};
    width: 10px;
}}

QScrollBar::handle:vertical {{
    background: {COLORS['border']};
    border-radius: 5px;
    min-height: 24px;
}}
"""


LOGO_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <rect x="4" y="4" width="56" height="56" rx="14" fill="#1B222C" stroke="#22C55E" stroke-width="3"/>
  <path d="M16 34 L27 45 L48 20" fill="none" stroke="#22C55E" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>
  <circle cx="48" cy="46" r="6" fill="#3B82F6"/>
</svg>"""


def create_app_icon(size: int = 64) -> QIcon:
    """Render the TollXpert Smart Audit Bot icon from inline SVG."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer = QSvgRenderer(LOGO_SVG.encode("utf-8"))
    renderer.render(painter)
    painter.end()
    return QIcon(pixmap)


def status_pill_style(status_text: str) -> str:
    """Return CSS style string for status indicator pills."""
    upper = (status_text or "").upper()
    if upper in ("GREEN", "CONNECTED", "AUDIT_PAGE_READY", "SUCCESS", "RUNNING"):
        bg, fg = "#14532D", "#4ADE80"
    elif upper in ("ORANGE", "PAUSED", "AWAITING_CONFIRM_APPROVAL", "ASSISTED", "WARNING"):
        bg, fg = "#78350F", "#FBBF24"
    elif upper in ("RED", "ERROR", "FAILED", "DISCONNECTED", "NETWORK_DISCONNECTED", "SESSION_EXPIRED"):
        bg, fg = "#7F1D1D", "#FCA5A5"
    elif upper in ("SELECTED", "DRY_RUN"):
        bg, fg = "#1E3A8A", "#93C5FD"
    else:
        bg, fg = "#27303D", "#9CA3AF"
    return (
        f"background-color: {bg}; color: {fg}; border-radius: 10px; "
        "padding: 3px 10px; font-weight: 700;"
    )
