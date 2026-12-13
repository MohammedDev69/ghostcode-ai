"""Global hotkey registration through RegisterHotKey (standard user).

Registration and its message loop live on a dedicated thread so hotkeys keep
working while the optional Qt windows are busy.  The thread pumps its own
message queue and stores no keyboard input.
"""

from __future__ import annotations

import ctypes
import logging
import threading

from PySide6.QtCore import QObject, Signal

from core.hotkey_spec import HotkeySpec
from windows import native_api

log = logging.getLogger(__name__)


class HotkeyRegisterError(RuntimeError):
    def __init__(self, message: str, *, code: int | None = None) -> None:
        super().__init__(message)
        self.code = code


class WinHotkeyBackend:
    """One dedicated thread per active hotkey set."""

    def __init__(self) -> None:
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self._stop_flag = threading.Event()
        self._error: tuple[int, str] | None = None
        self._active = False

    @property
    def active(self) -> bool:
        return self._active

    def start(self, hotkeys: list[HotkeySpec], on_hotkey) -> None:
        if self._thread and self._thread.is_alive():
            raise HotkeyRegisterError("Hotkeys are already registered")
        self._ready.clear()
        self._stop_flag.clear()
        self._error = None
        self._thread = threading.Thread(target=self._run, args=(hotkeys, on_hotkey), name="GhostCodeHotkeys", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout=4.0):
            raise HotkeyRegisterError("The hotkey thread did not start in time")
        if self._error:
            code, text = self._error
            self._thread.join(timeout=2.0)
            self._thread = None
            raise HotkeyRegisterError(self._describe(code, text), code=code)
        self._active = True

    def stop(self) -> None:
        thread = self._thread
        if not thread:
            return
        self._stop_flag.set()
        if self._thread_id:
            native_api.user32.PostThreadMessageW(self._thread_id, native_api.WM_QUIT, 0, 0)
        thread.join(timeout=2.5)
        self._thread = None
        self._thread_id = None
        self._active = False

    def _run(self, hotkeys: list[HotkeySpec], on_hotkey) -> None:
        registered: list[int] = []
        try:
            self._thread_id = native_api.kernel32.GetCurrentThreadId()
            for index, spec in enumerate(hotkeys, start=1):
                ok = native_api.user32.RegisterHotKey(
                    None, index, spec.registration_modifiers, spec.vk
                )
                if not ok:
                    code, text = native_api.last_error()
                    self._error = (code, text)
                    return
                registered.append(index)
            self._ready.set()
            log.info("Registered %s global hotkey(s)", len(registered))

            message = native_api.MSG()
            while not self._stop_flag.is_set():
                result = native_api.user32.GetMessageW(ctypes.byref(message), None, 0, 0)
                if result == 0 or result == -1:
                    break
                if message.message == native_api.WM_HOTKEY:
                    index = int(message.wParam) - 1
                    if 0 <= index < len(hotkeys):
                        try:
                            on_hotkey(index)
                        except Exception:
                            log.exception("Hotkey callback failed")
        finally:
            for index in registered:
                native_api.user32.UnregisterHotKey(None, index)
            self._active = False
            self._ready.set()
            log.info("Hotkey thread stopped and registrations released")

    @staticmethod
    def _describe(code: int, text: str) -> str:
        if code == native_api.ERROR_HOTKEY_ALREADY_REGISTERED:
            return "That hotkey is already used by another application. Choose a different combination in Settings."
        if code == native_api.ERROR_MOD_NOT_FOUND:
            return "The hotkey could not be registered because a required component is missing."
        return f"Could not register the hotkey: {text} (error {code})"


class HotkeyService(QObject):
    """Qt-facing wrapper: callbacks are re-emitted from the worker thread."""

    toggle_pressed = Signal()
    cancel_pressed = Signal()

    def __init__(self, backend: WinHotkeyBackend | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._backend = backend or WinHotkeyBackend()

    @property
    def registered(self) -> bool:
        return self._backend.active

    def register(self, toggle: str, cancel: str | None) -> None:
        from core.hotkey_spec import parse_hotkey

        specs = [parse_hotkey(toggle)]
        if cancel:
            specs.append(parse_hotkey(cancel))

        def dispatch(index: int) -> None:
            if index == 0:
                self.toggle_pressed.emit()
            elif index == 1:
                self.cancel_pressed.emit()

        self._backend.start(specs, dispatch)
        log.info("Global hotkeys active: %s%s", toggle, f", {cancel}" if cancel else "")

    def unregister(self) -> None:
        self._backend.stop()
