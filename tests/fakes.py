from __future__ import annotations

from types import SimpleNamespace
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from config.config_manager import AppConfig, ProviderSettings
from core.clipboard_manager import ClipboardError
from core.keyboard_capture import CaptureBuffer, KeyboardCaptureError
from core.hotkey_manager import HotkeyRegisterError


class FakeHotkeyService(QObject):
    toggle_pressed = Signal()
    cancel_pressed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.registered = False
        self.pairs: list[tuple[str, str]] = []
        self.next_error: HotkeyRegisterError | None = None
        self.unregister_calls = 0

    def register(self, toggle: str, cancel: str | None) -> None:
        if self.next_error is not None:
            error = self.next_error
            self.next_error = None
            raise error
        self.pairs.append((toggle, cancel or ""))
        self.registered = True

    def unregister(self) -> None:
        self.registered = False
        self.unregister_calls += 1


class FakeCapture:
    def __init__(self, max_chars: int = 20_000) -> None:
        self.buffer = CaptureBuffer(max_chars)
        self.active = False
        self.fail_start = False
        self.start_calls = 0
        self.stop_calls = 0
        self.cancel_calls = 0

    def start(self) -> None:
        self.start_calls += 1
        if self.fail_start:
            raise KeyboardCaptureError("simulated hook failure")
        self.active = True

    def stop(self) -> str:
        self.stop_calls += 1
        self.active = False
        return self.buffer.text()

    def cancel(self) -> None:
        self.cancel_calls += 1
        self.stop()
        self.buffer.clear()


class FakeClipboard:
    def __init__(self, text: str | None = "write me a function") -> None:
        self.text = text
        self.fail_get = False
        self.fail_set = False
        self.set_calls: list[str] = []
        self.copy_previous = ""

    def get_text(self) -> str | None:
        if self.fail_get:
            raise ClipboardError("simulated locked clipboard")
        return self.text

    def set_text(self, text: str) -> None:
        self.set_calls.append(text)
        if self.fail_set:
            raise ClipboardError("simulated clipboard set failure")
        self.text = text


class FakeWorker(QObject):
    succeeded = Signal(str, object)
    failed = Signal(str, str, bool)
    finished = Signal()

    def __init__(self, request) -> None:
        super().__init__()
        self.request = request
        self.started = False
        self.cancel_calls = 0

    def start(self) -> None:
        self.started = True

    def cancel(self) -> None:
        self.cancel_calls += 1

    def wait(self, timeout: int = 0) -> bool:
        return True

    def deleteLater(self) -> None:  # noqa: N802 - Qt API
        pass

    def succeed(self, raw: str, usage: int | None = None) -> None:
        self.succeeded.emit(raw, usage)
        self.finished.emit()

    def fail(self, kind: str, message: str, retryable: bool = True) -> None:
        self.failed.emit(kind, message, retryable)
        self.finished.emit()


class FakePasswordWatch:
    def __init__(self) -> None:
        self.callback = None
        self.started = False
        self.detect_on_start = False

    def start(self, callback) -> None:
        self.callback = callback
        self.started = True
        if self.detect_on_start:
            callback()

    def stop(self) -> None:
        self.started = False


class FakeConfigManager:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.last_warnings: list[str] = []
        self.key_error: str | None = None
        self.saved: list[AppConfig] = []
        self.fail_save = False

    def save(self, config: AppConfig) -> None:
        if self.fail_save:
            from config.config_manager import ConfigError

            raise ConfigError("simulated save failure")
        self.saved.append(config)


def default_test_config(**overrides) -> AppConfig:
    base = AppConfig(
        provider=ProviderSettings(
            base_url="https://api.test/v1",
            model="test-model",
            api_key="sk-test-key-1234567890",
        )
    )
    for key, value in overrides.items():
        section, _, field = key.partition("__")
        target = getattr(base, section)
        setattr(target, field, value)
    return base


def make_bundle(tmp_path: Path, **options) -> SimpleNamespace:
    from app.controller import ApplicationController

    config = options.pop("config", None) or default_test_config()
    hotkey = FakeHotkeyService()
    capture = FakeCapture()
    clipboard = FakeClipboard(options.pop("clipboard_text", "write me a function"))
    clipboard.fail_get = options.pop("clipboard_fail_get", False)
    clipboard.fail_set = options.pop("clipboard_fail_set", False)
    password_watch = FakePasswordWatch()
    manager = FakeConfigManager(tmp_path)
    manager.fail_save = options.pop("fail_save", False)
    workers: list[FakeWorker] = []

    def worker_factory(request):
        worker = FakeWorker(request)
        workers.append(worker)
        return worker

    if options.pop("capture_fail_start", False):
        capture.fail_start = True

    password_watch.detect_on_start = options.pop("password_on_start", False)
    send_copy = options.pop("send_copy", lambda: None)

    controller = ApplicationController(
        config,
        manager,
        hotkey_service=hotkey,
        capture_factory=lambda max_chars: capture,
        clipboard=clipboard,
        worker_factory=worker_factory,
        password_watch=password_watch,
        send_copy=send_copy,
        selection_delay=0,
    )
    notifications: list[tuple[str, str, str]] = []
    controller.notifications.shown.connect(
        lambda title, message, level: notifications.append((title, message, level))
    )
    return SimpleNamespace(
        controller=controller,
        hotkey=hotkey,
        capture=capture,
        clipboard=clipboard,
        password_watch=password_watch,
        manager=manager,
        workers=workers,
        notifications=notifications,
    )
