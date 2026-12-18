"""Composition root for the tray application and its optional windows."""

from __future__ import annotations

import logging

from PySide6.QtWidgets import QApplication, QMessageBox

from app.controller import ApplicationController
from config.config_manager import ConfigManager
from config.defaults import APP_NAME
from core.logging_setup import configure_logging
from ui.icons import about_text, app_icon
from ui.preview_dialog import ClipboardPreviewDialog
from ui.settings_window import SettingsWindow
from ui.toast import ToastManager
from ui.tray_manager import TrayManager
from ui.widgets.status_window import StatusWindow

log = logging.getLogger(__name__)


class Application:
    def __init__(
        self,
        qapp: QApplication,
        controller: ApplicationController,
        config_manager: ConfigManager,
    ) -> None:
        self._qapp = qapp
        self._controller = controller
        self._config_manager = config_manager
        self._settings: SettingsWindow | None = None
        self._status: StatusWindow | None = None
        self._toasts = ToastManager()
        self._quitting = False
        self._controller.set_input_preview_callback(self._preview_input)

        self.tray = TrayManager()
        self.tray.open_settings.connect(self.open_settings)
        self.tray.start_listening.connect(self._controller.toggle)
        self.tray.process_input.connect(self._controller.process_input)
        self.tray.cancel_session.connect(self._controller.cancel)
        self.tray.retry_last.connect(self._controller.retry)
        self.tray.copy_last.connect(self._controller.copy_last_result)
        self.tray.copy_history.connect(self._controller.copy_result_at)
        self.tray.test_connection.connect(self._test_connection)
        self.tray.about.connect(self.show_about)
        self.tray.exit_requested.connect(self.request_quit)

        self._controller.notifications.shown.connect(self._show_notification)
        self._controller.state_changed.connect(self._on_state_changed)
        self._controller.status_changed.connect(self._refresh)
        self._controller.processing_started.connect(self._on_processing_started)
        self._controller.processing_finished.connect(self._refresh)
        self._controller.hotkey_problem.connect(self._on_hotkey_problem)
        self._controller.config_changed.connect(self._on_config_changed)
        self._qapp.aboutToQuit.connect(self._cleanup)

    # ------------------------------------------------------------------ start
    def start(self, *, show_settings: bool = False) -> None:
        tray_available = self.tray.is_available()
        if tray_available:
            self.tray.show()
        else:
            log.warning("System tray is not available in this session")
            QMessageBox.warning(
                None,
                APP_NAME,
                "The Windows system tray is unavailable. GhostCode AI will keep running, "
                "but the settings window is the only way to control it.",
            )
        self._controller.start()
        self._refresh()
        if show_settings or not tray_available or not self._controller.config.general.launch_minimized:
            self.open_settings()

    # --------------------------------------------------------------- windows
    def open_settings(self) -> None:
        if self._controller.state.value == "listening":
            # Opening a text field while capture is active would capture it.
            self._controller.cancel()
        settings = self._ensure_settings()
        settings.show_window()

    def _preview_input(self, text: str, source: str) -> bool:
        from PySide6.QtWidgets import QDialog

        parent = self._settings if self._settings and self._settings.isVisible() else None
        dialog = ClipboardPreviewDialog(text, source, parent)
        return dialog.exec() == QDialog.DialogCode.Accepted

    def _ensure_settings(self) -> SettingsWindow:
        if self._settings is None:
            self._settings = SettingsWindow(
                self._controller, self._config_manager.data_dir
            )
            self._settings.setWindowIcon(app_icon())
        return self._settings

    def _ensure_status(self) -> StatusWindow:
        if self._status is None:
            self._status = StatusWindow()
            self._status.cancel_requested.connect(self._controller.cancel)
            self._status.copy_requested.connect(self._controller.copy_last_result)
            self._status.setWindowIcon(app_icon())
            self._status.update_snapshot(self._controller.status_snapshot())
        return self._status

    def _on_processing_started(self) -> None:
        if self._controller.config.general.show_window_during_processing:
            status = self._ensure_status()
            status.update_snapshot(self._controller.status_snapshot())
            if not status.isVisible():
                status.show()
        self._refresh()

    def _on_state_changed(self, state) -> None:
        if self._status is not None and self._status.isVisible():
            self._status.update_snapshot(self._controller.status_snapshot())
        if state.value == "processing":
            self._on_processing_started()
        self._refresh()

    def _refresh(self) -> None:
        snapshot = self._controller.status_snapshot()
        self.tray.update(snapshot)
        if self._status is not None:
            self._status.update_snapshot(snapshot)

    def _show_notification(self, title: str, message: str, level: str = "info") -> None:
        general = self._controller.config.general
        duration_ms = max(1000, int(general.notification_duration_seconds * 1000))
        if general.use_system_notifications and self.tray.is_available():
            self.tray.show_notification(title, message, level, duration_ms)
        else:
            self._toasts.show(
                title,
                message,
                level,
                duration_ms=duration_ms,
                sound=general.notification_sound,
            )

    def _on_hotkey_problem(self, message: str) -> None:
        log.warning("Hotkey problem: %s", message)
        if self._settings is not None:
            self._settings._refresh_status()

    def _on_config_changed(self, config) -> None:
        try:
            configure_logging(
                self._config_manager.log_dir,
                level=config.advanced.log_level,
                debug=config.advanced.debug_mode,
            )
            log.info("Log level refreshed to %s", config.advanced.log_level)
        except OSError:
            log.exception("Could not reconfigure logging")

    def _test_connection(self) -> None:
        self.open_settings()
        settings = self._ensure_settings()
        settings.nav.setCurrentRow(1)
        settings.run_connection_test()

    def show_about(self) -> None:
        parent = self._settings if self._settings and self._settings.isVisible() else None
        QMessageBox.about(parent, f"About {APP_NAME}", about_text(str(self._config_manager.data_dir)))

    # -------------------------------------------------------------- shutdown
    def request_quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        log.info("Exit requested")
        self.shutdown()
        self._qapp.quit()

    def shutdown(self) -> None:
        self._cleanup()

    def _cleanup(self) -> None:
        if getattr(self, "_cleaned", False):
            return
        self._cleaned = True
        try:
            self._controller.shutdown()
        except Exception:
            log.exception("Error during controller shutdown")
        if self._settings is not None:
            try:
                self._settings.shutdown()
            except Exception:
                log.exception("Error while closing settings")
            self._settings.hide()
        if self._status is not None:
            self._status.hide()
        self._toasts.close_all()
        try:
            self.tray.hide()
        except Exception:
            pass
