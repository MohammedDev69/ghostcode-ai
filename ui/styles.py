"""Dark indigo theme for the optional windows."""

from __future__ import annotations

ACCENT = "#7c3aed"
ACCENT_HOVER = "#8b5cf6"
ACCENT_SOFT = "#4c1d95"
BACKGROUND = "#080b14"
PANEL = "#0f1524"
CARD = "#131b2e"
CARD_ALT = "#171f33"
BORDER = "#26324a"
TEXT = "#e5e7eb"
MUTED = "#94a3b8"
DANGER = "#f87171"
SUCCESS = "#34d399"
WARNING = "#fbbf24"

APP_STYLESHEET = f"""
* {{
    font-family: "Segoe UI", "Inter", sans-serif;
    font-size: 10pt;
}}
QDialog, QWidget#Root {{
    background: {BACKGROUND};
    color: {TEXT};
}}
QLabel {{
    color: {TEXT};
    background: transparent;
}}
QLabel#Title {{
    font-size: 16pt;
    font-weight: 600;
    color: #f8fafc;
}}
QLabel#Subtitle, QLabel#Muted {{
    color: {MUTED};
}}
QLabel#SectionTitle {{
    font-size: 12pt;
    font-weight: 600;
    color: #f8fafc;
}}
QLabel#FieldHint {{
    color: {MUTED};
    font-size: 9pt;
}}
QLabel#Error {{
    color: {DANGER};
}}
QLabel#Success {{
    color: {SUCCESS};
}}
QWidget#Card {{
    background: {CARD};
    border: 1px solid {BORDER};
    border-radius: 12px;
}}
QFrame#Divider {{
    background: {BORDER};
    max-height: 1px;
    min-height: 1px;
    border: none;
}}
QListWidget#Nav {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 12px;
    padding: 8px;
    outline: 0;
}}
QListWidget#Nav::item {{
    color: {MUTED};
    border-radius: 8px;
    padding: 9px 12px;
    margin: 2px 0;
}}
QListWidget#Nav::item:selected {{
    background: {ACCENT_SOFT};
    color: #f5f3ff;
}}
QListWidget#Nav::item:hover:!selected {{
    background: {CARD_ALT};
    color: {TEXT};
}}
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox, QKeySequenceEdit {{
    background: {CARD_ALT};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 7px 9px;
    selection-background-color: {ACCENT};
    selection-color: white;
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus,
QDoubleSpinBox:focus, QComboBox:focus, QKeySequenceEdit:focus {{
    border: 1px solid {ACCENT_HOVER};
}}
QLineEdit:disabled, QPlainTextEdit:disabled, QSpinBox:disabled,
QDoubleSpinBox:disabled, QComboBox:disabled {{
    color: #64748b;
}}
QComboBox QAbstractItemView {{
    background: {CARD_ALT};
    color: {TEXT};
    border: 1px solid {BORDER};
    selection-background-color: {ACCENT_SOFT};
    selection-color: white;
    outline: 0;
}}
QPushButton {{
    background: {CARD_ALT};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 8px 16px;
}}
QPushButton:hover {{
    background: #1e2942;
    border-color: #35425e;
}}
QPushButton:pressed {{
    background: #121a2b;
}}
QPushButton:disabled {{
    color: #64748b;
    background: #101725;
    border-color: #1f2940;
}}
QPushButton#Primary {{
    background: {ACCENT};
    border: 1px solid {ACCENT};
    color: white;
    font-weight: 600;
}}
QPushButton#Primary:hover {{
    background: {ACCENT_HOVER};
    border-color: {ACCENT_HOVER};
}}
QPushButton#Danger {{
    color: {DANGER};
    border-color: #5b2530;
}}
QPushButton#Danger:hover {{
    background: #2a1218;
}}
QPushButton#Ghost {{
    background: transparent;
    border: 1px solid transparent;
    color: {MUTED};
}}
QToolButton {{
    background: transparent;
    color: {MUTED};
    border: 1px solid transparent;
    border-radius: 6px;
    padding: 4px 8px;
}}
QToolButton:hover {{
    color: {TEXT};
    background: {CARD_ALT};
}}
QCheckBox {{
    color: {TEXT};
    spacing: 9px;
    padding: 4px 0;
}}
QCheckBox::indicator {{
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 1px solid #3b4964;
    background: {CARD_ALT};
}}
QCheckBox::indicator:hover {{
    border-color: {ACCENT_HOVER};
}}
QCheckBox::indicator:checked {{
    background: {ACCENT};
    border-color: {ACCENT};
    image: none;
}}
QScrollArea {{
    border: none;
    background: transparent;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #2b3852;
    border-radius: 4px;
    min-height: 30px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QToolTip {{
    background: {CARD};
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 6px;
}}
QMenu {{
    background: {CARD};
    color: {TEXT};
    border: 1px solid {BORDER};
    border-radius: 8px;
    padding: 6px;
}}
QMenu::item {{
    padding: 7px 22px;
    border-radius: 6px;
}}
QMenu::item:selected {{
    background: {ACCENT_SOFT};
}}
QMenu::item:disabled {{
    color: #64748b;
}}
QMenu::separator {{
    height: 1px;
    background: {BORDER};
    margin: 5px 8px;
}}
QMessageBox {{
    background: {BACKGROUND};
}}
"""

STATE_CHIP_COLORS = {
    "idle": ("#16351f", "#4ade80"),
    "listening": ("#3a2d08", "#facc15"),
    "processing": ("#102747", "#60a5fa"),
    "completed": ("#0f3229", "#34d399"),
    "error": ("#3a1218", "#f87171"),
}
