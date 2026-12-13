"""Live driver for the end-to-end test: focuses its own window, sends the
global hotkey, types a request, and waits for the generated code on the
clipboard.

It refuses to type anything unless its own window is the foreground window, so
a failed focus cannot leak keystrokes into another application.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import time
from ctypes import wintypes
from pathlib import Path

os.environ.pop("QT_QPA_PLATFORM", None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget

from core.clipboard_manager import ClipboardManager

VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_SPACE = 0x20
VK_G = 0x47
KEYEVENTF_KEYUP = 0x0002

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
user32.keybd_event.restype = None
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
user32.AttachThreadInput.restype = wintypes.BOOL
user32.BringWindowToTop.argtypes = [wintypes.HWND]
user32.BringWindowToTop.restype = wintypes.BOOL
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.GetCurrentThreadId.restype = wintypes.DWORD


def key(vk: int, up: bool = False) -> None:
    scan = user32.MapVirtualKeyW(vk, 0)
    user32.keybd_event(vk, scan, KEYEVENTF_KEYUP if up else 0, 0)


def tap(vk: int, hold: float = 0.02) -> None:
    key(vk)
    time.sleep(hold)
    key(vk, True)


def send_hotkey() -> None:
    key(VK_CONTROL)
    key(VK_SHIFT)
    time.sleep(0.05)
    tap(VK_G)
    time.sleep(0.05)
    key(VK_SHIFT, True)
    key(VK_CONTROL, True)


def type_text(app: QApplication, text: str) -> None:
    for char in text:
        if char == " ":
            vk = VK_SPACE
        elif char.isalnum():
            vk = ord(char.upper())
        else:
            raise RuntimeError(f"Unsupported driver character: {char!r}")
        tap(vk)
        app.processEvents()
        time.sleep(0.04)


def use_us_layout() -> bool:
    try:
        user32.LoadKeyboardLayoutW.argtypes = [wintypes.LPCWSTR, wintypes.UINT]
        user32.LoadKeyboardLayoutW.restype = wintypes.HANDLE
        user32.ActivateKeyboardLayout.argtypes = [wintypes.HANDLE, wintypes.UINT]
        user32.ActivateKeyboardLayout.restype = wintypes.HANDLE
        user32.GetKeyboardLayoutNameW.argtypes = [wintypes.LPWSTR]
        user32.GetKeyboardLayoutNameW.restype = wintypes.BOOL
        hkl = user32.LoadKeyboardLayoutW("00000409", 0x00000001 | 0x00000100)
        if hkl:
            user32.ActivateKeyboardLayout(hkl, 0x00000100)
        return bool(hkl)
    except Exception:
        return False


def layout_name() -> str:
    buffer = ctypes.create_unicode_buffer(16)
    try:
        user32.GetKeyboardLayoutNameW(buffer)
    except Exception:
        return "unknown"
    return buffer.value


def focus_window(app: QApplication, widget: QWidget) -> bool:
    hwnd = int(widget.winId())
    app.processEvents()
    time.sleep(0.2)
    current = user32.GetForegroundWindow()
    if current == hwnd:
        return True
    target_thread = user32.GetWindowThreadProcessId(current, None) if current else 0
    own_thread = kernel32.GetCurrentThreadId()
    attached = bool(user32.AttachThreadInput(own_thread, target_thread, True)) if target_thread else False
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(own_thread, target_thread, False)
    app.processEvents()
    time.sleep(0.35)
    return user32.GetForegroundWindow() == hwnd


def main() -> int:
    result_path = Path(sys.argv[1])
    expected_code = sys.argv[2]
    request_text = sys.argv[3] if len(sys.argv) > 3 else "code please"
    report = {"ok": False, "error": "", "clipboard": "", "focused": False}

    app = QApplication([])
    window = QWidget()
    window.setWindowTitle("GhostCode AI live test target")
    window.resize(420, 140)
    layout = QVBoxLayout(window)
    edit = QLineEdit()
    edit.setPlaceholderText("GhostCode live test input")
    layout.addWidget(edit)
    window.show()
    window.raise_()
    window.activateWindow()
    use_us_layout()
    report["layout"] = layout_name()
    edit.setFocus(Qt.FocusReason.OtherFocusReason)
    app.processEvents()

    clipboard = ClipboardManager(retries=10, delay=0.02)
    sentinel = "ghostcode-live-test-sentinel"
    clipboard.set_text(sentinel)

    try:
        if not focus_window(app, window):
            report["error"] = "Test window could not be focused; no keys were sent."
            return 2
        report["focused"] = True
        time.sleep(0.3)
        send_hotkey()  # enter LISTENING
        time.sleep(2.0)
        type_text(app, request_text)
        time.sleep(0.6)
        app.processEvents()
        report["typed"] = edit.text()
        send_hotkey()  # stop capture and process
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            app.processEvents()
            try:
                current = clipboard.get_text()
            except Exception:
                current = None
            if current and current != sentinel and (not expected_code or expected_code in current):
                report["ok"] = True
                report["clipboard"] = current
                return 0
            time.sleep(0.15)
        report["clipboard"] = clipboard.get_text() or ""
        report["error"] = "Generated code did not reach the clipboard."
        return 1
    finally:
        report_path = result_path
        report_path.write_text(json.dumps(report), encoding="utf-8")
        window.close()
        app.quit()


if __name__ == "__main__":
    sys.exit(main())
