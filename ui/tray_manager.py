"""System tray icon, dynamic menu and notification surface."""

from __future__ import annotations

import logging

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from app.state_manager import AppState
from ui.icons import state_icon

log = logging.getLogger(__name__)


class TrayManager(QObject):
    open_settings = Signal()
    start_listening = Signal()
    process_input = Signal()
    cancel_session = Signal()
    retry_last = Signal()
    copy_last = Signal()
    copy_history = Signal(int)
    test_connection = Signal()
    about = Signal()
    exit_requested = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._snapshot: dict = {}
        self._state = AppState.IDLE

        self.icon = QSystemTrayIcon(state_icon(AppState.IDLE), self)
        self.icon.setToolTip("GhostCode AI — Idle")
        self.menu = QMenu()

        self.status_action = QAction("Status: Idle", self.menu)
        self.status_action.setEnabled(False)
        self.start_action = QAction("Start Listening", self.menu)
        self.process_action = QAction("Process Input", self.menu)
        self.cancel_action = QAction("Cancel Current Session", self.menu)
        self.retry_action = QAction("Retry Last Request", self.menu)
        self.copy_action = QAction("Copy Last Result", self.menu)
        self.history_menu = QMenu("Recent Results", self.menu)
        self.settings_action = QAction("Open Settings…", self.menu)
        self.test_action = QAction("Test API Connection", self.menu)
        self.about_action = QAction("About GhostCode AI", self.menu)
        self.exit_action = QAction("Exit", self.menu)

        self.menu.addAction(self.status_action)
        self.menu.addSeparator()
        self.menu.addAction(self.start_action)
        self.menu.addAction(self.process_action)
        self.menu.addAction(self.cancel_action)
        self.menu.addAction(self.retry_action)
        self.menu.addAction(self.copy_action)
        self.menu.addMenu(self.history_menu)
        self.menu.addSeparator()
        self.menu.addAction(self.settings_action)
        self.menu.addAction(self.test_action)
        self.menu.addAction(self.about_action)
        self.menu.addSeparator()
        self.menu.addAction(self.exit_action)

        self.start_action.triggered.connect(self.start_listening)
        self.process_action.triggered.connect(self.process_input)
        self.cancel_action.triggered.connect(self.cancel_session)
        self.retry_action.triggered.connect(self.retry_last)
        self.copy_action.triggered.connect(self.copy_last)
        self.history_menu.triggered.connect(
            lambda action: self.copy_history.emit(action.data())
        )
        self.settings_action.triggered.connect(self.open_settings)
        self.test_action.triggered.connect(self.test_connection)
        self.about_action.triggered.connect(self.about)
        self.exit_action.triggered.connect(self.exit_requested)
        self.icon.activated.connect(self._on_activated)

        self.icon.setContextMenu(self.menu)

    def show(self) -> None:
        self.icon.show()

    def hide(self) -> None:
        self.icon.hide()

    def is_available(self) -> bool:
        return QSystemTrayIcon.isSystemTrayAvailable()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason is QSystemTrayIcon.ActivationReason.DoubleClick:
            self.open_settings.emit()

    def set_state(self, state: AppState) -> None:
        self._state = state
        self.icon.setIcon(state_icon(state))
        hotkey = self._snapshot.get("hotkey", "")
        suffix = f" ({hotkey})" if hotkey else ""
        self.icon.setToolTip(f"GhostCode AI — {state.label}{suffix}")

    def update(self, snapshot: dict) -> None:
        self._snapshot = snapshot
        state = AppState(snapshot.get("state", "idle"))
        self.set_state(state)
        capture_hint = ""
        if state is AppState.LISTENING and snapshot.get("capture_length"):
            capture_hint = f" — {snapshot['capture_length']} chars"
        mode = snapshot.get("input_mode", "keyboard")
        idle_like = state in (AppState.IDLE, AppState.COMPLETED, AppState.ERROR)
        self.start_action.setText(
            "Process Clipboard"
            if mode == "clipboard"
            else "Process Selection"
            if mode == "selection"
            else "Start Listening"
        )
        self.start_action.setEnabled(idle_like)
        self.process_action.setEnabled(state is AppState.LISTENING)
        self.cancel_action.setEnabled(state in (AppState.LISTENING, AppState.PROCESSING))
        self.retry_action.setEnabled(
            state in (AppState.ERROR, AppState.COMPLETED)
            and (bool(snapshot.get("has_input")) or mode in ("clipboard", "selection"))
        )
        self.copy_action.setEnabled(bool(snapshot.get("has_result")))
        self.test_action.setEnabled(state is not AppState.PROCESSING)
        self._rebuild_history(snapshot.get("result_history", []))
        model = snapshot.get("model", "")
        self.status_action.setText(
            f"Status: {state.label}{capture_hint}  •  {model}" if model else f"Status: {state.label}"
        )

    def _rebuild_history(self, entries: list[dict]) -> None:
        self.history_menu.clear()
        if not entries:
            empty = QAction("No results in this session", self.history_menu)
            empty.setEnabled(False)
            self.history_menu.addAction(empty)
            return
        for entry in entries[:10]:
            preview = str(entry.get("preview", "")).strip()
            if len(preview) > 42:
                preview = preview[:39] + "..."
            label = f"{entry.get('index', 0) + 1}. {entry.get('time', '')} - {entry.get('characters', 0)} chars - {preview}"
            action = QAction(label, self.history_menu)
            action.setData(int(entry.get("index", 0)))
            self.history_menu.addAction(action)

    def show_notification(
        self,
        title: str,
        message: str,
        level: str = "info",
        duration_ms: int = 4500,
    ) -> None:
        mapping = {
            "error": QSystemTrayIcon.MessageIcon.Critical,
            "warning": QSystemTrayIcon.MessageIcon.Warning,
            "success": QSystemTrayIcon.MessageIcon.Information,
            "listening": QSystemTrayIcon.MessageIcon.Information,
            "processing": QSystemTrayIcon.MessageIcon.Information,
        }
        icon = mapping.get(level, QSystemTrayIcon.MessageIcon.Information)
        try:
            self.icon.showMessage(title, message, icon, max(1000, int(duration_ms)))
        except Exception:  # pragma: no cover - tray shell failure
            log.exception("Could not show a tray notification")

    def set_icon(self, icon: QIcon) -> None:
        self.icon.setIcon(icon)
