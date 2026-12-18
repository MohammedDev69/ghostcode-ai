from __future__ import annotations

from PySide6.QtCore import Qt

from ui.toast import Toast, ToastManager


def test_toast_manager_shows_and_dismisses(qapp):
    manager = ToastManager()
    try:
        manager.show("GhostCode AI - Test", "Notifications work.", "success")
        qapp.processEvents()
        assert manager.active == 1
        toast = manager._toasts[0]
        assert isinstance(toast, Toast)
        assert toast.isVisible()
        assert toast.title_label.text() == "GhostCode AI - Test"
        assert "Notifications work." in toast.message_label.text()
        assert toast.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
        assert toast.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
        toast.close()
        qapp.processEvents()
        assert manager.active == 0
    finally:
        manager.close_all()


def test_toast_manager_uses_configured_duration(qapp):
    manager = ToastManager()
    try:
        manager.show("Title", "Message", "info", duration_ms=3000)
        qapp.processEvents()
        assert manager._toasts[0]._auto_close_ms == 3000
    finally:
        manager.close_all()


def test_toast_manager_caps_the_stack(qapp):
    manager = ToastManager()
    try:
        for index in range(5):
            manager.show(f"Title {index}", f"Message {index}", "info")
            qapp.processEvents()
        assert manager.active <= 3
    finally:
        manager.close_all()
    qapp.processEvents()
    assert manager.active == 0


def test_toast_levels_render(qapp):
    manager = ToastManager()
    try:
        for level in ("info", "success", "warning", "error", "listening", "processing"):
            manager.show("Title", "Message", level)
        qapp.processEvents()
        assert manager.active == 3
    finally:
        manager.close_all()
