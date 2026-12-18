"""Best-effort password-field detection through Windows UI Automation.

UIA is a standard user-level API.  Detection can fail (custom controls, secure
desktops, IME composition); callers treat ``None`` as "unknown" and expose the
clipboard input mode as the safe alternative.
"""

from __future__ import annotations

import ctypes
import logging
import threading
import uuid
from ctypes import wintypes

from windows.native_api import IS_WINDOWS

log = logging.getLogger(__name__)

UIA_IS_PASSWORD_PROPERTY_ID = 30019
VT_EMPTY = 0
VT_NULL = 1
VT_I4 = 3
VT_BOOL = 11
CLSCTX_INPROC_SERVER = 1
COINIT_MULTITHREADED = 0x0
RPC_E_CHANGED_MODE = -2147417850

CLSID_CUIAutomation = "{FF48DBA4-60EF-4201-AA87-54103EEF594E}"
IID_IUIAutomation = "{30CBE57D-D9D0-452A-AB13-7AC5AC4825EE}"

ole32 = ctypes.WinDLL("ole32", use_last_error=True) if IS_WINDOWS else None
uia_dll = ctypes.WinDLL("UIAutomationCore", use_last_error=True) if IS_WINDOWS else None


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_string(cls, text: str) -> "GUID":
        return cls.from_buffer_copy(uuid.UUID(text).bytes_le)


class VARIANT(ctypes.Structure):
    # 24 bytes on 64-bit Windows; only VT and the first 8 data bytes are read.
    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("wReserved1", ctypes.c_ushort),
        ("wReserved2", ctypes.c_ushort),
        ("wReserved3", ctypes.c_ushort),
        ("data", ctypes.c_ubyte * 16),
    ]


if IS_WINDOWS:
    ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wintypes.DWORD]
    ole32.CoInitializeEx.restype = ctypes.c_long
    ole32.CoUninitialize.argtypes = []
    ole32.CoUninitialize.restype = None
    ole32.CoCreateInstance.argtypes = [
        ctypes.POINTER(GUID),
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    ole32.CoCreateInstance.restype = ctypes.c_long


def _method(interface: ctypes.c_void_p, index: int, *argtypes):
    vtable = ctypes.cast(interface, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
    address = ctypes.cast(vtable[index], ctypes.c_void_p).value
    if not address:
        raise OSError("Empty COM vtable entry")
    prototype = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)
    return prototype(address)


class FocusedElementProbe:
    """Creates IUIAutomation once and answers 'is the focused control a password?'."""

    def __init__(self) -> None:
        self._automation: ctypes.c_void_p | None = None
        self._com_initialised = False

    def _init_com(self) -> bool:
        if not IS_WINDOWS:
            return False
        result = ole32.CoInitializeEx(None, COINIT_MULTITHREADED)
        if result < 0:
            if result == RPC_E_CHANGED_MODE:
                log.debug("COM was already initialised with another concurrency model")
                return True
            log.debug("CoInitializeEx failed: 0x%08X", result & 0xFFFFFFFF)
            return False
        self._com_initialised = True
        return True

    def open(self) -> bool:
        if self._automation is not None:
            return True
        if not self._init_com():
            return False
        clsid = GUID.from_string(CLSID_CUIAutomation)
        iid = GUID.from_string(IID_IUIAutomation)
        pointer = ctypes.c_void_p()
        hr = ole32.CoCreateInstance(
            ctypes.byref(clsid), None, CLSCTX_INPROC_SERVER, ctypes.byref(iid), ctypes.byref(pointer)
        )
        if hr < 0 or not pointer.value:
            log.debug("Could not create the UI Automation client: 0x%08X", hr & 0xFFFFFFFF)
            return False
        self._automation = pointer
        return True

    def close(self) -> None:
        if self._automation is not None:
            try:
                _method(self._automation, 2)()
            except Exception:
                pass
            self._automation = None
        # Deliberately do not call CoUninitialize here.  UI Automation can
        # disconnect its RPC proxies asynchronously; uninitialising the
        # apartment immediately after Release caused intermittent Windows
        # RPC_E_DISCONNECTED fatal exceptions/hangs under Python ctypes.  The
        # apartment is process/thread-scoped and is reclaimed by Windows.
        self._com_initialised = False

    def check(self) -> bool | None:
        """True if a password control has focus, False if not, None if unknown."""
        if not IS_WINDOWS:
            return None
        try:
            if not self.open():
                return None
            element = ctypes.c_void_p()
            hr = _method(
                self._automation, 8, ctypes.POINTER(ctypes.c_void_p)
            )(self._automation, ctypes.byref(element))
            if hr < 0 or not element.value:
                return None
            try:
                variant = VARIANT()
                hr = _method(
                    element, 10, ctypes.c_int, ctypes.POINTER(VARIANT)
                )(element, UIA_IS_PASSWORD_PROPERTY_ID, ctypes.byref(variant))
                if hr < 0:
                    return None
                if variant.vt == VT_BOOL:
                    return ctypes.c_short.from_buffer_copy(bytes(variant.data[:2])).value != 0
                if variant.vt == VT_I4:
                    return ctypes.c_int.from_buffer_copy(bytes(variant.data[:4])).value != 0
                if variant.vt in (VT_EMPTY, VT_NULL):
                    return None
                return None
            finally:
                try:
                    _method(element, 2)()
                except Exception:
                    pass
        except Exception:
            log.debug("UI Automation password check failed", exc_info=True)
            return None


def is_focused_element_password() -> bool | None:
    probe = FocusedElementProbe()
    try:
        return probe.check()
    finally:
        probe.close()


class PasswordWatch:
    """Polls UIA on a daemon thread while a capture session is active.

    A focused password field ends the session before the hook captures the
    first keystroke in almost all applications; a custom control that hides
    its UIA password property cannot be detected (documented limitation).
    """

    def __init__(self, interval: float = 0.25) -> None:
        self._interval = max(0.05, interval)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self, on_password) -> None:
        self.stop()
        self._stop.clear()

        def run() -> None:
            probe = FocusedElementProbe()
            try:
                while not self._stop.is_set():
                    if probe.check() is True:
                        on_password()
                        return
                    if self._stop.wait(self._interval):
                        return
            finally:
                probe.close()

        self._thread = threading.Thread(target=run, name="GhostCodePasswordWatch", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=0.8)
        self._thread = None
