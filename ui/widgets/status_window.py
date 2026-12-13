"""Compact always-optional status window shown during processing."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ui.styles import CARD, MUTED, STATE_CHIP_COLORS, TEXT


class StatusWindow(QWidget):
    cancel_requested = Signal()
    copy_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("GhostCode AI — Status")
        self.setWindowFlag(Qt.WindowType.Tool, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setMinimumWidth(430)
        self.setStyleSheet(f"QWidget {{ background: {CARD}; color: {TEXT}; }}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)

        header = QHBoxLayout()
        self.state_chip = QLabel("IDLE")
        self.state_chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.state_chip.setFixedHeight(24)
        self.state_chip.setMinimumWidth(84)
        header.addWidget(self.state_chip)
        title = QLabel("GhostCode AI")
        title.setStyleSheet("font-size: 12pt; font-weight: 600; color: #f8fafc;")
        header.addWidget(title)
        header.addStretch(1)
        layout.addLayout(header)

        self.details = QLabel("")
        self.details.setWordWrap(True)
        self.details.setStyleSheet(f"color: {MUTED};")
        layout.addWidget(self.details)

        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("color: #f87171;")
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.result_edit = QPlainTextEdit()
        self.result_edit.setReadOnly(True)
        self.result_edit.setFont(QFont("Cascadia Mono", 9))
        self.result_edit.setMinimumHeight(90)
        self.result_edit.setMaximumHeight(160)
        self.result_edit.hide()
        layout.addWidget(self.result_edit)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.copy_button = QPushButton("Copy result")
        self.copy_button.clicked.connect(self.copy_requested)
        self.copy_button.hide()
        buttons.addWidget(self.copy_button)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setObjectName("Danger")
        self.cancel_button.clicked.connect(self.cancel_requested)
        buttons.addWidget(self.cancel_button)
        layout.addLayout(buttons)

        hint = QLabel("Closing this window does not stop the background agent.")
        hint.setStyleSheet(f"color: {MUTED}; font-size: 8.5pt;")
        layout.addWidget(hint)

        self._state = "idle"

    def update_snapshot(self, snapshot: dict) -> None:
        state = snapshot.get("state", "idle")
        self._state = state
        background, foreground = STATE_CHIP_COLORS.get(state, STATE_CHIP_COLORS["idle"])
        self.state_chip.setText(snapshot.get("state_label", state).upper())
        self.state_chip.setStyleSheet(
            f"background: {background}; color: {foreground}; border-radius: 6px;"
            "font-weight: 600; font-size: 9pt; padding: 2px 10px;"
        )
        self.details.setText(
            f"Model: {snapshot.get('model', 'not configured')}\n"
            f"Input: {snapshot.get('input_mode', 'keyboard')}   •   "
            f"Hotkey: {snapshot.get('hotkey', '')}"
            + (
                f"\nUsage: {snapshot['last_usage']} total tokens"
                if snapshot.get("last_usage") is not None
                else ""
            )
        )
        error = snapshot.get("last_error", "")
        self.error_label.setText(error)
        self.error_label.setVisible(bool(error) and state == "error")
        preview = snapshot.get("result_preview", "")
        self.result_edit.setPlainText(preview)
        self.result_edit.setVisible(bool(preview))
        self.copy_button.setVisible(bool(snapshot.get("has_result")))
        self.cancel_button.setEnabled(state in ("listening", "processing"))
        self.cancel_button.setText("Cancel request" if state == "processing" else "Cancel session")
        self.setWindowTitle(f"GhostCode AI — {snapshot.get('state_label', 'Status')}")
