"""Self-rendered desktop notifications.

Windows toasts are often suppressed by Focus Assist, per-app notification
settings, or a missing AppUserModelID registration.  These cards are drawn by
GhostCode itself, appear above the taskbar without stealing focus, and work in
any interactive desktop session.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

log = logging.getLogger(__name__)

_ACCENTS = {
    "success": "#10b981",
    "error": "#ef4444",
    "warning": "#f59e0b",
    "listening": "#facc15",
    "processing": "#3b82f6",
    "info": "#7c3aed",
}


class Toast(QWidget):
    dismissed = Signal(object)

    def __init__(self, title: str, message: str, level: str = "info", parent=None, duration_ms: int = 6500) -> None:
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setWindowTitle("GhostCode AI notification")
        self.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setFixedWidth(392)
        self._dismissed = False

        accent = _ACCENTS.get(level, _ACCENTS["info"])
        self.setStyleSheet(
            """
            QWidget#Toast {
                background: #0f1524;
                border: 1px solid #2a3650;
                border-radius: 12px;
            }
            QLabel { background: transparent; }
            """
        )

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        bar = QFrame()
        bar.setFixedWidth(5)
        bar.setStyleSheet(f"background: {accent}; border-top-left-radius: 11px; border-bottom-left-radius: 11px;")
        outer.addWidget(bar)

        content = QVBoxLayout()
        content.setContentsMargins(14, 12, 14, 13)
        content.setSpacing(5)
        self.title_label = QLabel(title)
        self.title_label.setStyleSheet("color: #f8fafc; font-size: 10pt; font-weight: 600;")
        self.title_label.setWordWrap(True)
        self.message_label = QLabel(message)
        self.message_label.setStyleSheet("color: #cbd5e1; font-size: 9.5pt;")
        self.message_label.setWordWrap(True)
        self.message_label.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        content.addWidget(self.title_label)
        content.addWidget(self.message_label)
        outer.addLayout(content, 1)

        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(28)
        shadow.setOffset(0, 5)
        shadow.setColor(QColor(0, 0, 0, 160))
        self.setGraphicsEffect(shadow)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.close)
        self._auto_close_ms = max(1500, int(duration_ms))

    def show_toast(self) -> None:
        self.adjustSize()
        self.show()
        self.raise_()
        self._timer.start(self._auto_close_ms)

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt API
        if self.isVisible():
            self._timer.start(2500)
        super().leaveEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt API
        self.close()
        super().mousePressEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt API
        self._timer.stop()
        if not self._dismissed:
            self._dismissed = True
            self.dismissed.emit(self)
        super().closeEvent(event)


class ToastManager(QObject):
    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._toasts: list[Toast] = []

    @property
    def active(self) -> int:
        return len(self._toasts)

    def show(
        self,
        title: str,
        message: str,
        level: str = "info",
        *,
        duration_ms: int = 6500,
        sound: bool = False,
    ) -> None:
        if len(self._toasts) >= 3:
            oldest = self._toasts.pop(0)
            try:
                oldest.dismissed.disconnect()
            except (RuntimeError, TypeError):
                pass
            oldest.close()
            oldest.deleteLater()
        toast = Toast(title, message, level, duration_ms=duration_ms)
        toast.dismissed.connect(self._remove)
        self._toasts.append(toast)
        toast.show_toast()
        if sound:
            QApplication.beep()
        self._reposition()
        log.info("Desktop notification shown (%s)", level)

    def _remove(self, toast: Toast) -> None:
        if toast in self._toasts:
            self._toasts.remove(toast)
        toast.deleteLater()
        self._reposition()

    def close_all(self) -> None:
        for toast in list(self._toasts):
            try:
                toast.dismissed.disconnect()
            except (RuntimeError, TypeError):
                pass
            toast.close()
            toast.deleteLater()
        self._toasts.clear()

    def _reposition(self) -> None:
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        bounds = screen.availableGeometry()
        y = bounds.bottom() - 14
        for toast in reversed(self._toasts):
            if not toast.isVisible():
                continue
            height = max(toast.height(), toast.sizeHint().height())
            x = bounds.right() - toast.width() - 14
            toast.move(max(bounds.left() + 8, x), max(bounds.top() + 8, y - height))
            y -= height + 10
