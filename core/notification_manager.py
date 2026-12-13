"""Notification policy: opt-in, sanitised, never used for captured text."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal

log = logging.getLogger(__name__)


class NotificationManager(QObject):
    shown = Signal(str, str, str)  # title, message, level

    def __init__(self, enabled: bool = True, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._enabled = enabled

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)

    def notify(self, title: str, message: str, level: str = "info", *, force: bool = False) -> None:
        if not self._enabled and not force:
            log.debug("Notification suppressed (%s)", title)
            return
        clean = " ".join(str(message).split())
        if len(clean) > 350:
            clean = clean[:347] + "..."
        self.shown.emit(str(title)[:80], clean, level)
