"""Application controller: the only place that decides state transitions.

The controller owns no windows.  The tray and settings UI observe its signals,
which keeps the background workflow testable without a GUI.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import QObject, Signal

from app.state_manager import AppState, InvalidTransition, StateManager
from config.config_manager import AppConfig, ConfigError, ConfigManager
from core.clipboard_manager import ClipboardError, ClipboardManager
from core.code_extractor import extract_code
from core.hotkey_manager import HotkeyRegisterError, HotkeyService
from core.keyboard_capture import KeyboardCapture, KeyboardCaptureError
from core.notification_manager import NotificationManager
from core.privacy_manager import PrivacyManager
from core.worker import AIRequest, AIRequestWorker
from providers.base import ErrorKind
from windows import startup
from windows.native_api import send_ctrl_c
from windows.password_detection import PasswordWatch

log = logging.getLogger(__name__)

WorkerFactory = Callable[[AIRequest], object]


@dataclass(frozen=True)
class ResultEntry:
    code: str
    source: str
    usage: int | None
    created_at: str


class ApplicationController(QObject):
    state_changed = Signal(object)  # AppState
    status_changed = Signal()
    result_ready = Signal(str)
    result_cleared = Signal()
    config_changed = Signal(object)
    hotkey_problem = Signal(str)
    processing_started = Signal()
    processing_finished = Signal()
    _password_detected_internal = Signal()

    def __init__(
        self,
        config: AppConfig,
        config_manager: ConfigManager,
        *,
        hotkey_service: HotkeyService | None = None,
        capture_factory: Callable[[int], KeyboardCapture] = KeyboardCapture,
        clipboard: ClipboardManager | None = None,
        worker_factory: WorkerFactory | None = None,
        password_watch: PasswordWatch | None = None,
        send_copy: Callable[[], None] = send_ctrl_c,
        selection_delay: float = 0.18,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._config_manager = config_manager
        self._privacy = PrivacyManager(config)
        self._notifications = NotificationManager(config.general.enable_notifications, self)
        self._state = StateManager(parent=self)
        self._state.state_changed.connect(self._on_state_changed)

        self._hotkeys = hotkey_service or HotkeyService(parent=self)
        self._hotkeys.toggle_pressed.connect(self.toggle)
        self._hotkeys.cancel_pressed.connect(self.cancel)

        self._capture_factory = capture_factory
        self._capture: KeyboardCapture | None = None
        self._clipboard = clipboard or ClipboardManager()
        self._worker_factory = worker_factory or (lambda request: AIRequestWorker(request))
        self._password_watch = password_watch or PasswordWatch()
        self._send_copy = send_copy
        self._selection_delay = max(0.0, selection_delay)
        self._password_detected_internal.connect(self._on_password_detected)

        self._worker = None
        self._worker_token = 0
        self._last_input = ""
        self._last_source = ""
        self._last_result = ""
        self._last_usage: int | None = None
        self._result_history: list[ResultEntry] = []
        self._preview_callback: Callable[[str, str], bool] | None = None
        self._last_error = ""
        self._last_error_retryable = False
        self._hotkey_error = ""
        self._shutting_down = False

    # ------------------------------------------------------------------ state
    @property
    def state(self) -> AppState:
        return self._state.state

    @property
    def config(self) -> AppConfig:
        return self._config

    @property
    def notifications(self) -> NotificationManager:
        return self._notifications

    @property
    def last_result(self) -> str:
        return self._last_result

    @property
    def result_history(self) -> list[ResultEntry]:
        return list(reversed(self._result_history))

    def set_input_preview_callback(self, callback: Callable[[str, str], bool] | None) -> None:
        self._preview_callback = callback

    @property
    def last_error(self) -> str:
        return self._last_error

    @property
    def last_input(self) -> str:
        return self._last_input

    @property
    def hotkey_error(self) -> str:
        return self._hotkey_error

    @property
    def capture(self) -> KeyboardCapture | None:
        return self._capture

    def status_snapshot(self) -> dict:
        mode = self._privacy.effective_input_mode()
        return {
            "state": self.state.value,
            "state_label": self.state.label,
            "model": self._config.provider.model or "not configured",
            "provider": self._config.provider.provider_name,
            "input_mode": mode,
            "hotkey": self._config.keyboard.global_hotkey,
            "cancel_hotkey": self._config.keyboard.cancel_hotkey,
            "hotkey_registered": bool(self._hotkeys.registered),
            "hotkey_error": self._hotkey_error,
            "has_result": bool(self._last_result),
            "result_preview": self._last_result[:4000],
            "last_usage": self._last_usage,
            "result_history": [
                {
                    "index": index,
                    "preview": entry.code[:100].replace("\n", " "),
                    "characters": len(entry.code),
                    "source": entry.source,
                    "time": entry.created_at,
                    "usage": entry.usage,
                }
                for index, entry in enumerate(reversed(self._result_history))
            ],
            "last_error": self._last_error,
            "has_input": bool(self._last_input),
            "capture_length": len(self._capture.buffer) if self._capture else 0,
        }

    def _transition(self, target: AppState) -> bool:
        if self.state is target:
            return True
        try:
            self._state.transition(target)
            return True
        except InvalidTransition:
            log.warning("Ignoring invalid state transition %s -> %s", self.state.value, target.value)
            return False

    def _on_state_changed(self, new_state, old_state) -> None:
        log.info("State: %s -> %s", old_state.value if old_state else "-", new_state.value)
        self.state_changed.emit(new_state)
        self.status_changed.emit()

    def _notify(self, title: str, message: str, level: str = "info", *, force: bool = False) -> None:
        self._notifications.notify(title, message, level, force=force)

    # --------------------------------------------------------------- lifecycle
    def start(self) -> None:
        for warning in getattr(self._config_manager, "last_warnings", []):
            self._notify("GhostCode AI — Configuration", warning, "warning")
        key_error = getattr(self._config_manager, "key_error", None)
        if key_error:
            self._notify("GhostCode AI — API key", key_error, "warning")
        if self._config.general.start_with_windows:
            # Refresh the path in case the executable was moved.
            try:
                startup.enable()
            except OSError:
                log.exception("Could not refresh the startup registration")
        self._register_hotkeys(notify_failure=True)
        self.status_changed.emit()

    def _register_hotkeys(self, *, notify_failure: bool) -> None:
        keyboard = self._config.keyboard
        try:
            self._hotkeys.register(keyboard.global_hotkey, keyboard.cancel_hotkey)
            self._hotkey_error = ""
            self.status_changed.emit()
        except HotkeyRegisterError as exc:
            self._hotkey_error = str(exc)
            log.warning("Hotkey registration failed: %s", exc)
            self.hotkey_problem.emit(str(exc))
            if notify_failure:
                self._notify(
                    "GhostCode AI — Hotkeys unavailable",
                    f"{exc} You can still use the tray menu.",
                    "warning",
                )
            self.status_changed.emit()

    def shutdown(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        log.info("Shutting down controller")
        self._password_watch.stop()
        if self._capture is not None:
            try:
                self._capture.cancel()
            except Exception:
                log.exception("Error while stopping keyboard capture")
            self._capture = None
        worker = self._worker
        if worker is not None:
            try:
                worker.cancel()
                if not worker.wait(3000):
                    log.warning("AI worker did not stop in time; terminating it at shutdown")
                    worker.terminate()
                    worker.wait(1000)
            except Exception:
                log.exception("Error while stopping the AI worker")
        self._worker = None
        self._worker_token += 1
        try:
            self._hotkeys.unregister()
        except Exception:
            log.exception("Error while unregistering hotkeys")
        self._password_watch.stop()
        self._state.reset(AppState.IDLE)

    # ------------------------------------------------------------------ toggle
    def toggle(self) -> None:
        try:
            state = self.state
            if state in (AppState.IDLE, AppState.COMPLETED, AppState.ERROR):
                mode = self._privacy.effective_input_mode()
                if mode == "keyboard":
                    self.start_listening()
                else:
                    self._process_from_clipboard(mode)
            elif state is AppState.LISTENING:
                self.process_input()
            elif state is AppState.PROCESSING:
                self._notify("GhostCode AI", "A request is already in progress.", "info")
        except Exception:
            log.exception("Unexpected error in hotkey toggle")
            self._enter_error("Unexpected error. Please try again.", keep_input=True, retryable=True)

    # ---------------------------------------------------------------- listening
    def start_listening(self) -> None:
        if self.state is AppState.LISTENING or self.state is AppState.PROCESSING:
            return
        allowed, reason = self._privacy.keyboard_capture_allowed()
        if not allowed:
            self._notify("GhostCode AI — Input capture", reason, "warning")
            return
        if not self._transition(AppState.LISTENING):
            return
        self._last_error = ""
        if self._privacy.capture_indicator_enabled:
            self._notify(
                "GhostCode AI — Listening",
                f"Type your request. Press {self._config.keyboard.global_hotkey} to send, "
                f"{self._config.keyboard.cancel_hotkey} to cancel.",
                "listening",
            )
        self.status_changed.emit()

        try:
            capture = self._capture_factory(self._config.keyboard.max_capture_chars)
            if hasattr(capture, "set_ignored_hotkeys"):
                from core.hotkey_spec import parse_hotkey

                capture.set_ignored_hotkeys(
                    [
                        parse_hotkey(self._config.keyboard.global_hotkey),
                        parse_hotkey(self._config.keyboard.cancel_hotkey),
                    ]
                )
            capture.start()
        except KeyboardCaptureError as exc:
            self._enter_error(str(exc), keep_input=False, retryable=True)
            return
        except Exception:
            log.exception("Could not start keyboard capture")
            self._enter_error(
                "Could not start keyboard capture. Use Clipboard input mode instead.",
                keep_input=False,
                retryable=True,
            )
            return
        self._capture = capture
        if self._privacy.password_detection_enabled:
            self._password_watch.start(lambda: self._password_detected_internal.emit())
        self.status_changed.emit()

    def _on_password_detected(self) -> None:
        if self.state is not AppState.LISTENING:
            return
        self._abort_listening(
            "A password field received focus. Capture stopped and the buffer was discarded."
        )

    def _stop_capture(self, *, clear_buffer: bool) -> str:
        self._password_watch.stop()
        capture = self._capture
        self._capture = None
        if capture is None:
            return ""
        try:
            text = capture.stop()
        except Exception:
            log.exception("Keyboard capture failed to stop cleanly")
            text = capture.buffer.text()
        if clear_buffer:
            capture.buffer.clear()
        self.status_changed.emit()
        return text

    def _abort_listening(self, message: str) -> None:
        self._stop_capture(clear_buffer=True)
        self._transition(AppState.IDLE)
        self._notify("GhostCode AI — Capture stopped", message, "warning")
        self.processing_finished.emit()

    # ----------------------------------------------------------------- process
    def process_input(self) -> None:
        if self.state is not AppState.LISTENING:
            return
        text = self._stop_capture(clear_buffer=True)
        if not text.strip():
            self._transition(AppState.IDLE)
            self._notify(
                "GhostCode AI — Nothing captured",
                "No text was captured, so nothing was sent. Press the hotkey to start again.",
                "warning",
            )
            self.processing_finished.emit()
            return
        self._start_processing(text, "keyboard")

    def _process_from_clipboard(self, mode: str) -> None:
        if self.state is AppState.PROCESSING:
            return
        self._last_source = mode
        try:
            if mode == "selection":
                before = self._clipboard.get_text()
                self._send_copy()
                if self._selection_delay:
                    time.sleep(self._selection_delay)
                text = self._clipboard.get_text()
                if not text or (before is not None and text == before):
                    self._enter_error(
                        "No selected text was found. Select text in the other application and try again.",
                        keep_input=False,
                        retryable=True,
                        source="selection",
                    )
                    return
            else:
                text = self._clipboard.get_text()
        except ClipboardError as exc:
            self._enter_error(str(exc), keep_input=False, retryable=True, source=mode)
            return
        if not text or not text.strip():
            self._enter_error(
                "The clipboard contains no text. Copy your request first.",
                keep_input=False,
                retryable=True,
                source=mode,
            )
            return
        if self._config.general.confirm_clipboard_input and self._preview_callback is not None:
            try:
                proceed = bool(self._preview_callback(text, mode))
            except Exception:
                log.exception("Input preview failed")
                proceed = False
            if not proceed:
                self._notify(
                    "GhostCode AI - Input cancelled",
                    "The clipboard text was not sent.",
                    "warning",
                )
                return
        self._start_processing(text, mode)

    def _start_processing(self, text: str, source: str) -> None:
        if self.state is AppState.PROCESSING:
            self._notify("GhostCode AI", "A request is already in progress.", "info")
            return
        self._last_usage = None
        if not text.strip():
            self._enter_error("There is no input to process.", keep_input=False, retryable=True, source=source)
            return
        self._last_input = text
        self._last_source = source
        provider = self._config.provider
        if not provider.base_url or not provider.model:
            self._enter_error(
                "The AI provider is not configured. Open Settings → AI Provider and set a base URL and model.",
                keep_input=True,
                retryable=True,
                source=source,
            )
            return
        if self.state is AppState.LISTENING:
            self._stop_capture(clear_buffer=True)
        if not self._transition(AppState.PROCESSING):
            return

        self._last_error = ""
        self._last_error_retryable = False
        self._last_usage = None
        self._worker_token += 1
        token = self._worker_token
        request = AIRequest(
            provider=self._config.provider.model_copy(deep=True),
            generation=self._config.generation.model_copy(deep=True),
            retry_count=self._config.advanced.retry_count,
            user_text=text,
        )
        try:
            worker = self._worker_factory(request)
        except Exception:
            log.exception("Could not create the AI worker")
            self._enter_error("Could not start the request.", keep_input=True, retryable=True, source=source)
            return
        worker.succeeded.connect(
            lambda raw, usage, token=token: self._on_worker_succeeded(token, raw, usage)
        )
        worker.failed.connect(
            lambda kind, message, retryable, token=token: self._on_worker_failed(
                token, kind, message, retryable
            )
        )
        worker.finished.connect(lambda worker=worker: self._on_worker_finished(worker))
        self._worker = worker
        self.processing_started.emit()
        self._notify(
            "GhostCode AI — Processing",
            f"Sending your request to {self._config.provider.model}…",
            "processing",
        )
        try:
            worker.start()
        except Exception:
            log.exception("Could not start the AI worker")
            self._worker = None
            self._enter_error("Could not start the request.", keep_input=True, retryable=True, source=source)

    def _on_worker_succeeded(self, token: int, raw_response: str, usage: object = None) -> None:
        if token != self._worker_token or self._shutting_down:
            return
        strategy = self._config.generation.extraction_strategy
        try:
            code = extract_code(raw_response, strategy)
        except Exception:
            log.exception("Code extraction failed")
            code = ""
        if not code.strip():
            self._enter_error(
                "The AI returned no usable code. Try rephrasing the request.",
                keep_input=True,
                retryable=True,
                source=self._last_source,
            )
            return
        self._last_result = code
        self._last_usage = usage if isinstance(usage, int) and not isinstance(usage, bool) else None
        self._result_history.append(
            ResultEntry(
                code=code,
                source=self._last_source,
                usage=self._last_usage,
                created_at=time.strftime("%H:%M:%S"),
            )
        )
        del self._result_history[:-10]
        self.result_ready.emit(code)
        try:
            self._clipboard.set_text(code)
        except ClipboardError as exc:
            self._enter_error(
                f"Code was generated but the clipboard is busy. Use Copy Last Result. ({exc})",
                keep_input=True,
                retryable=False,
                source=self._last_source,
            )
            return
        self._transition(AppState.COMPLETED)
        usage_text = (
            f" {self._last_usage} tokens used." if self._last_usage is not None else ""
        )
        self._notify(
            "GhostCode AI — Code ready",
            f"Copied {len(code)} characters.{usage_text} Press CTRL+V to paste.",
            "success",
        )
        self.processing_finished.emit()

    def _on_worker_failed(self, token: int, kind: str, message: str, retryable: bool) -> None:
        if token != self._worker_token or self._shutting_down:
            return
        friendly = {
            ErrorKind.AUTH.value: f"Authentication failed. Check the API key. {message}",
            ErrorKind.QUOTA.value: message,
            ErrorKind.RATE_LIMIT.value: message,
            ErrorKind.TIMEOUT.value: "The request timed out. Check the connection or raise the timeout in Settings.",
            ErrorKind.NETWORK.value: message,
            ErrorKind.INVALID_RESPONSE.value: message,
            ErrorKind.CONFIG.value: message,
            ErrorKind.REQUEST.value: message,
            ErrorKind.CANCELLED.value: "Request cancelled.",
        }.get(kind, message or "The request failed.")
        if kind == ErrorKind.CANCELLED.value:
            return
        self._enter_error(friendly, keep_input=True, retryable=retryable, source=self._last_source)
        # Never log the provider message: it may echo the user's prompt.
        log.warning("AI request failed (%s)", kind)

    def _on_worker_finished(self, worker) -> None:
        if self._worker is worker:
            self._worker = None
        try:
            worker.deleteLater()
        except Exception:
            pass

    def _enter_error(
        self,
        message: str,
        *,
        keep_input: bool,
        retryable: bool,
        source: str | None = None,
    ) -> None:
        message = PrivacyManager.redact(message, self._config.provider.api_key)
        self._last_error = message
        self._last_error_retryable = retryable
        if source is not None:
            self._last_source = source
        if not keep_input:
            self._last_input = ""
        if self.state is AppState.PROCESSING:
            self._transition(AppState.ERROR)
        elif self.state is AppState.LISTENING:
            self._stop_capture(clear_buffer=True)
            self._transition(AppState.ERROR)
        elif self.state is not AppState.ERROR:
            self._transition(AppState.ERROR)
        self._notify("GhostCode AI — Error", message, "error")
        self.processing_finished.emit()
        self.status_changed.emit()

    # ---------------------------------------------------------------- actions
    def retry(self) -> None:
        if self.state is AppState.PROCESSING:
            return
        if self._last_input:
            self._start_processing(self._last_input, self._last_source or "keyboard")
            return
        if self._last_source in ("clipboard", "selection"):
            self._process_from_clipboard(self._last_source)
            return
        self.start_listening()

    def cancel(self) -> None:
        state = self.state
        if state is AppState.LISTENING:
            self._abort_listening("Session cancelled. Nothing was sent.")
        elif state is AppState.PROCESSING:
            self._worker_token += 1
            worker = self._worker
            if worker is not None:
                try:
                    worker.cancel()
                except Exception:
                    log.exception("Could not cancel the AI request")
            self._last_input = ""
            self._transition(AppState.IDLE)
            self._notify("GhostCode AI — Cancelled", "The request was cancelled.", "warning")
            self.processing_finished.emit()
        elif state in (AppState.COMPLETED, AppState.ERROR):
            self._last_input = ""
            self._transition(AppState.IDLE)
            self.processing_finished.emit()

    def copy_last_result(self) -> None:
        if not self._last_result:
            self._notify("GhostCode AI", "There is no generated code to copy yet.", "info")
            return
        try:
            self._clipboard.set_text(self._last_result)
        except ClipboardError as exc:
            self._notify("GhostCode AI - Clipboard", str(exc), "error")
            return
        self._notify(
            "GhostCode AI - Copied",
            f"{len(self._last_result)} characters are on the clipboard.",
            "success",
        )

    def copy_result_at(self, index: int) -> None:
        history = self.result_history
        if index < 0 or index >= len(history):
            self._notify("GhostCode AI", "That result is no longer in this session.", "info")
            return
        entry = history[index]
        try:
            self._clipboard.set_text(entry.code)
        except ClipboardError as exc:
            self._notify("GhostCode AI - Clipboard", str(exc), "error")
            return
        self._notify(
            "GhostCode AI - Copied",
            f"{len(entry.code)} characters from {entry.created_at} are on the clipboard.",
            "success",
        )

    def clear_result_history(self) -> None:
        self._result_history.clear()
        self.status_changed.emit()

    def clear_session(self) -> None:
        if self.state is AppState.LISTENING:
            self._stop_capture(clear_buffer=False)
        if self.state is AppState.PROCESSING:
            self.cancel()
        self._last_input = ""
        self._last_source = ""
        self._last_error = ""
        if self.state is not AppState.IDLE:
            self._transition(AppState.IDLE)
        self.status_changed.emit()

    def clear_last_result(self) -> None:
        self._last_result = ""
        self._last_usage = None
        self.result_cleared.emit()
        self.status_changed.emit()
    # ------------------------------------------------------------------ config
    def update_config(self, new_config: AppConfig, *, persist: bool = True) -> None:
        old = self._config
        hotkeys_changed = (
            new_config.keyboard.global_hotkey != old.keyboard.global_hotkey
            or new_config.keyboard.cancel_hotkey != old.keyboard.cancel_hotkey
        )
        hotkeys_reloaded = False
        if hotkeys_changed:
            self._hotkeys.unregister()
            try:
                self._hotkeys.register(
                    new_config.keyboard.global_hotkey, new_config.keyboard.cancel_hotkey
                )
                hotkeys_reloaded = True
                self._hotkey_error = ""
            except HotkeyRegisterError as exc:
                self._hotkey_error = str(exc)
                try:
                    self._hotkeys.register(old.keyboard.global_hotkey, old.keyboard.cancel_hotkey)
                except HotkeyRegisterError:
                    self._hotkey_error += " The previous hotkey could not be restored either."
                self.hotkey_problem.emit(str(exc))
                self.status_changed.emit()
                raise

        if persist:
            try:
                self._config_manager.save(new_config)
            except ConfigError:
                if hotkeys_reloaded:
                    self._hotkeys.unregister()
                    try:
                        self._hotkeys.register(
                            old.keyboard.global_hotkey, old.keyboard.cancel_hotkey
                        )
                    except HotkeyRegisterError:
                        log.exception("Could not restore previous hotkeys")
                raise

        if new_config.general.start_with_windows != old.general.start_with_windows:
            try:
                startup.sync(new_config.general.start_with_windows)
            except OSError as exc:
                log.exception("Could not update startup registration")
                self._notify(
                    "GhostCode AI — Startup",
                    f"The Windows startup entry could not be updated: {exc}",
                    "warning",
                )

        self._config = new_config
        self._privacy.update(new_config)
        self._notifications.set_enabled(new_config.general.enable_notifications)
        if self.state is AppState.LISTENING and (
            new_config.privacy.disable_input_capture
            or new_config.keyboard.input_mode != "keyboard"
        ):
            self.cancel()
        self.config_changed.emit(new_config)
        self.status_changed.emit()
        log.info("Configuration applied")
