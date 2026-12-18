from __future__ import annotations

import pytest

from core.clipboard_manager import ClipboardError, ClipboardManager
from windows import native_api


@pytest.fixture
def clipboard_manager():
    manager = ClipboardManager(retries=12, delay=0.02)
    try:
        previous = manager.get_text()
    except ClipboardError:
        previous = None
    yield manager
    if previous is not None:
        try:
            manager.set_text(previous)
        except ClipboardError:
            pass


def test_clipboard_unicode_multiline_roundtrip(clipboard_manager):
    text = "def f():\n    return 'héllo • 世界'\n"
    clipboard_manager.set_text(text)
    restored = clipboard_manager.get_text()
    assert restored is not None
    assert restored.replace("\r\n", "\n") == text


def test_clipboard_converts_to_windows_newlines(clipboard_manager):
    clipboard_manager.set_text("a\nb\nc")
    restored = clipboard_manager.get_text()
    assert restored == "a\r\nb\r\nc"


def test_clipboard_normalises_existing_crlf(clipboard_manager):
    clipboard_manager.set_text("a\r\nb")
    restored = clipboard_manager.get_text()
    assert restored == "a\r\nb"


def test_clipboard_large_text(clipboard_manager):
    text = "x" * 200_000
    clipboard_manager.set_text(text)
    assert clipboard_manager.get_text() == text


def test_clipboard_rejects_empty_result(clipboard_manager):
    with pytest.raises(ClipboardError):
        clipboard_manager.set_text("")


def test_clipboard_retries_when_locked(monkeypatch):
    manager = ClipboardManager(retries=3, delay=0)
    calls = []
    monkeypatch.setattr(native_api.user32, "OpenClipboard", lambda *args: calls.append(1) or 0)
    with pytest.raises(ClipboardError):
        manager.set_text("data")
    assert len(calls) == 3


def test_clipboard_get_reports_a_locked_clipboard(monkeypatch):
    manager = ClipboardManager(retries=2, delay=0)
    monkeypatch.setattr(native_api.user32, "OpenClipboard", lambda *args: 0)
    with pytest.raises(ClipboardError):
        manager.get_text()


def test_clipboard_set_retries_when_empty_fails(monkeypatch):
    manager = ClipboardManager(retries=2, delay=0)
    calls = []

    def fake_empty():
        calls.append(1)
        return 0

    monkeypatch.setattr(native_api.user32, "OpenClipboard", lambda *args: 1)
    monkeypatch.setattr(native_api.user32, "CloseClipboard", lambda *args: 1)
    monkeypatch.setattr(native_api.user32, "EmptyClipboard", fake_empty)
    with pytest.raises(ClipboardError):
        manager.set_text("data")
    assert len(calls) == 2
