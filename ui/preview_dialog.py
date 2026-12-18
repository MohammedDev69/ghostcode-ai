"""Preview clipboard/selection input before it is sent to the provider."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)


class ClipboardPreviewDialog(QDialog):
    def __init__(self, text: str, source: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("GhostCode AI - Send this text?")
        self.setMinimumSize(640, 420)
        self.resize(720, 500)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(10)
        title = QLabel("Review the text before sending it to Token Harbor")
        title.setObjectName("SectionTitle")
        layout.addWidget(title)
        self.details = QLabel(f"Source: {source}    •    {len(text)} characters")
        self.details.setObjectName("Muted")
        layout.addWidget(self.details)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setFont(QFont("Cascadia Mono", 9))
        self.preview.setPlainText(text[:30_000])
        layout.addWidget(self.preview, 1)
        hint = QLabel("Nothing is sent until you press Send. This text stays in memory only.")
        hint.setObjectName("FieldHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        send = QPushButton("Send")
        send.setObjectName("Primary")
        send.setDefault(True)
        send.clicked.connect(self.accept)
        buttons.addWidget(send)
        layout.addLayout(buttons)
