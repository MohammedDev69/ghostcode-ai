"""Native Windows clipboard access with retries and Unicode support."""

from __future__ import annotations

import ctypes
import logging
import time

from windows import native_api

log = logging.getLogger(__name__)


class ClipboardError(RuntimeError):
    pass


class ClipboardManager:
    def __init__(self, retries: int = 8, delay: float = 0.03) -> None:
        self.retries = max(1, int(retries))
        self.delay = max(0.0, float(delay))

    @staticmethod
    def to_clipboard_text(text: str) -> str:
        """Use Windows CRLF so every editor pastes multiline code correctly."""
        return text.replace("\r\n", "\n").replace("\r", "\n").replace("\n", "\r\n")

    def _open_once(self) -> bool:
        return bool(native_api.user32.OpenClipboard(None))

    def _open(self) -> bool:
        for attempt in range(self.retries):
            if self._open_once():
                return True
            if attempt + 1 < self.retries:
                time.sleep(self.delay)
        return False

    def get_text(self) -> str | None:
        if not native_api.IS_WINDOWS:
            return None
        if not self._open():
            raise ClipboardError("The clipboard is currently locked by another application.")
        try:
            if not native_api.user32.IsClipboardFormatAvailable(native_api.CF_UNICODETEXT):
                return None
            handle = native_api.user32.GetClipboardData(native_api.CF_UNICODETEXT)
            if not handle:
                return None
            pointer = native_api.kernel32.GlobalLock(handle)
            if not pointer:
                return None
            try:
                return ctypes.wstring_at(pointer)
            finally:
                native_api.kernel32.GlobalUnlock(handle)
        finally:
            native_api.user32.CloseClipboard()

    def set_text(self, text: str) -> None:
        if not native_api.IS_WINDOWS:
            raise ClipboardError("Clipboard access requires Windows")
        if text == "":
            raise ClipboardError("Refusing to copy an empty result")
        encoded = self.to_clipboard_text(text)
        size = (len(encoded) + 1) * ctypes.sizeof(ctypes.c_wchar)

        for attempt in range(self.retries):
            if not self._open_once():
                if attempt + 1 < self.retries:
                    time.sleep(self.delay)
                continue
            handle = None
            try:
                if not native_api.user32.EmptyClipboard():
                    continue
                handle = native_api.kernel32.GlobalAlloc(native_api.GMEM_MOVEABLE, size)
                if not handle:
                    continue
                pointer = native_api.kernel32.GlobalLock(handle)
                if not pointer:
                    native_api.kernel32.GlobalFree(handle)
                    handle = None
                    continue
                try:
                    source = ctypes.create_unicode_buffer(encoded)
                    ctypes.memmove(pointer, source, size)
                finally:
                    native_api.kernel32.GlobalUnlock(handle)
                # SetClipboardData takes ownership after a successful call.
                if native_api.user32.SetClipboardData(native_api.CF_UNICODETEXT, handle):
                    handle = None
                    log.info("Copied %s characters to the clipboard", len(text))
                    return
            finally:
                if handle:
                    native_api.kernel32.GlobalFree(handle)
                native_api.user32.CloseClipboard()
            if attempt + 1 < self.retries:
                time.sleep(self.delay)

        raise ClipboardError(
            "The clipboard is busy or unavailable. The code is still available in the tray menu."
        )
