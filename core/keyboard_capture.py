"""On-demand low-level keyboard capture.

The hook exists only between :meth:`KeyboardCapture.start` and
:meth:`KeyboardCapture.stop`.  It never suppresses a keystroke: the foreground
application always receives everything the user types.  Captured text lives in
memory only and is never logged or persisted.
"""

from __future__ import annotations

import ctypes
import logging
import threading
import unicodedata

from core.hotkey_spec import MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, HotkeySpec
from windows import native_api

log = logging.getLogger(__name__)

_STOP_MESSAGE = native_api.WM_APP + 101
_MODIFIER_VKS = {
    native_api.VK_SHIFT,
    native_api.VK_LSHIFT,
    native_api.VK_RSHIFT,
    native_api.VK_CONTROL,
    native_api.VK_LCONTROL,
    native_api.VK_RCONTROL,
    native_api.VK_MENU,
    native_api.VK_LMENU,
    native_api.VK_RMENU,
    native_api.VK_LWIN,
    native_api.VK_RWIN,
    native_api.VK_CAPITAL,
    native_api.VK_NUMLOCK,
    native_api.VK_SCROLL,
    native_api.VK_PAUSE,
}


_DEAD_ACCENTS = {
    "\u00b4": "\u0301",  # acute
    "\u0060": "\u0300",  # grave
    "\u02c6": "\u0302",  # circumflex
    "\u005e": "\u0302",
    "\u02dc": "\u0303",  # tilde
    "\u007e": "\u0303",
    "\u00a8": "\u0308",  # diaeresis
    "\u00b8": "\u0327",  # cedilla
}


class KeyboardCaptureError(RuntimeError):
    pass


class CaptureBuffer:
    """Thread-safe text buffer with Backspace/Enter handling."""

    def __init__(self, max_chars: int = 20_000) -> None:
        self._max_chars = max(0, int(max_chars))
        self._chunks: list[str] = []
        self._length = 0
        self._lock = threading.Lock()
        self.truncated = False

    def append(self, text: str) -> None:
        if not text:
            return
        with self._lock:
            if self._max_chars <= 0 or self._length >= self._max_chars:
                self.truncated = True
                return
            room = self._max_chars - self._length
            if len(text) > room:
                text = text[:room]
                self.truncated = True
            self._chunks.append(text)
            self._length += len(text)

    def backspace(self) -> None:
        with self._lock:
            if not self._chunks:
                return
            last = self._chunks[-1]
            # Delete one visible character: a base codepoint plus any trailing
            # combining marks belongs to the same grapheme. shortcut: ZWJ emoji
            # sequences still take several presses.
            cut = len(last)
            while cut > 1 and unicodedata.combining(last[cut - 1]):
                cut -= 1
            cut = max(0, cut - 1)
            if cut == 0:
                self._chunks.pop()
                self._length -= len(last)
            else:
                self._chunks[-1] = last[:cut]
                self._length -= len(last) - cut

    def clear(self) -> None:
        with self._lock:
            self._chunks.clear()
            self._length = 0
            self.truncated = False

    def text(self) -> str:
        with self._lock:
            return "".join(self._chunks)

    def __len__(self) -> int:
        with self._lock:
            return self._length


class KeyTranslator:
    """Converts virtual-key events into text for one capture session."""

    def __init__(self, ignored_hotkeys: list[HotkeySpec] | None = None) -> None:
        self.pending_dead = ""
        self._ignored = list(ignored_hotkeys or [])

    def _is_activation_hotkey(
        self, vk: int, *, ctrl: bool, alt: bool, shift: bool, win: bool
    ) -> bool:
        for spec in self._ignored:
            if spec.vk != vk:
                continue
            if (
                bool(spec.modifiers & MOD_CONTROL) == ctrl
                and bool(spec.modifiers & MOD_ALT) == alt
                and bool(spec.modifiers & MOD_SHIFT) == shift
                and bool(spec.modifiers & MOD_WIN) == win
            ):
                return True
        return False

    def translate(
        self,
        vk: int,
        scan_code: int,
        state,
        layout: int,
        *,
        ctrl: bool,
        alt: bool,
        win: bool,
        shift: bool = False,
    ) -> str:
        if vk in _MODIFIER_VKS:
            return ""
        if self._is_activation_hotkey(vk, ctrl=ctrl, alt=alt, shift=shift, win=win):
            return ""
        # Ctrl/Alt combinations are shortcuts, not prose. AltGr arrives as
        # Ctrl+Alt and is therefore allowed through.
        if win:
            return ""
        if (ctrl or alt) and not (ctrl and alt):
            return ""
        if vk == native_api.VK_BACK:
            self.pending_dead = ""
            return "\b"
        if vk == native_api.VK_RETURN:
            self.pending_dead = ""
            return "\n"
        if vk in (
            native_api.VK_TAB,
            native_api.VK_ESCAPE,
            native_api.VK_UP,
            native_api.VK_DOWN,
            native_api.VK_LEFT,
            native_api.VK_RIGHT,
            native_api.VK_HOME,
            native_api.VK_END,
            native_api.VK_PRIOR,
            native_api.VK_NEXT,
            native_api.VK_INSERT,
            native_api.VK_DELETE,
        ):
            return ""

        text, is_dead = native_api.translate_key(vk, scan_code, state, layout)
        if is_dead:
            # Compose the accent ourselves; the foreground app keeps its own
            # dead-key state untouched.
            self.pending_dead = text
            return ""
        if not text:
            return ""
        if self.pending_dead:
            dead = _DEAD_ACCENTS.get(self.pending_dead, self.pending_dead)
            composed = unicodedata.normalize("NFC", text + dead)
            self.pending_dead = ""
            return composed
        return text


class KeyboardCapture:
    def __init__(self, max_chars: int = 20_000) -> None:
        self.buffer = CaptureBuffer(max_chars)
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self._error: tuple[int, str] | None = None
        self._active = False
        self._lock = threading.Lock()
        self._ignored_hotkeys: list[HotkeySpec] = []

    def set_ignored_hotkeys(self, hotkeys: list[HotkeySpec]) -> None:
        """Exclude the activation/cancel combinations from the text buffer."""
        self._ignored_hotkeys = list(hotkeys)

    @property
    def active(self) -> bool:
        return self._active

    @property
    def error(self) -> tuple[int, str] | None:
        return self._error

    def start(self) -> None:
        if not native_api.IS_WINDOWS:
            raise KeyboardCaptureError("Keyboard capture requires Windows")
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise KeyboardCaptureError("Keyboard capture is already active")
            self.buffer.clear()
            self._ready.clear()
            self._error = None
            self._thread = threading.Thread(
                target=self._run, name="GhostCodeKeyboardHook", daemon=True
            )
            self._thread.start()
        if not self._ready.wait(timeout=3.0):
            raise KeyboardCaptureError("The keyboard hook did not start in time")
        if self._error:
            code, message = self._error
            self._thread = None
            raise KeyboardCaptureError(f"Could not start keyboard capture: {message} (error {code})")
        self._active = True

    def stop(self) -> str:
        thread = self._thread
        if not thread:
            self._active = False
            return self.buffer.text()
        if self._thread_id:
            native_api.user32.PostThreadMessageW(self._thread_id, _STOP_MESSAGE, 0, 0)
        thread.join(timeout=2.5)
        if thread.is_alive():
            log.warning("Keyboard hook thread did not stop in time; posting stop again")
            if self._thread_id:
                native_api.user32.PostThreadMessageW(self._thread_id, _STOP_MESSAGE, 0, 0)
            thread.join(timeout=1.0)
        self._thread = None
        self._thread_id = None
        self._active = False
        return self.buffer.text()

    def cancel(self) -> None:
        self.stop()
        self.buffer.clear()

    # ------------------------------------------------------------------ hook
    def _run(self) -> None:
        self._thread_id = native_api.kernel32.GetCurrentThreadId()
        hook_handle = None
        translator = KeyTranslator(self._ignored_hotkeys)

        def low_level_proc(n_code, w_param, l_param):
            try:
                if n_code == native_api.HC_ACTION and w_param in (
                    native_api.WM_KEYDOWN,
                    native_api.WM_SYSKEYDOWN,
                ):
                    info = ctypes.cast(
                        l_param, ctypes.POINTER(native_api.KBDLLHOOKSTRUCT)
                    ).contents
                    ctrl = native_api.is_ctrl_down()
                    alt = native_api.is_alt_down()
                    win = native_api.is_win_down()
                    shift = native_api.is_shift_down()
                    state = native_api.modifier_key_state()
                    layout = native_api.foreground_keyboard_layout()
                    text = translator.translate(
                        info.vkCode,
                        info.scanCode,
                        state,
                        layout,
                        ctrl=ctrl,
                        alt=alt,
                        win=win,
                        shift=shift,
                    )
                    if text == "\b":
                        self.buffer.backspace()
                    elif text:
                        self.buffer.append(text)
            except Exception:
                # A low-level hook must never let an exception escape: it would
                # be silently dropped by Windows and could destabilise input.
                log.debug("Keyboard hook callback ignored an exception", exc_info=True)
            return native_api.user32.CallNextHookEx(None, n_code, w_param, l_param)

        try:
            callback = native_api.HOOKPROC(low_level_proc)
            module = native_api.kernel32.GetModuleHandleW(None)
            hook_handle = native_api.user32.SetWindowsHookExW(
                native_api.WH_KEYBOARD_LL, ctypes.cast(callback, ctypes.c_void_p), module, 0
            )
            if not hook_handle:
                code, message = native_api.last_error()
                self._error = (code, message)
                self._ready.set()
                return
            self._ready.set()
            log.info("Keyboard capture hook installed (session-scoped)")

            message = native_api.MSG()
            while True:
                result = native_api.user32.GetMessageW(
                    ctypes.byref(message), None, 0, 0
                )
                if result == 0 or result == -1:
                    break
                if message.message == _STOP_MESSAGE:
                    break
        finally:
            if hook_handle:
                native_api.user32.UnhookWindowsHookEx(hook_handle)
            self._active = False
            if not self._ready.is_set():
                self._ready.set()
            log.info("Keyboard capture hook removed")
