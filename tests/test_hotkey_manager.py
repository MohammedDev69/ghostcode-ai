from __future__ import annotations

import ctypes
import threading

import pytest

from core.hotkey_manager import (
    HotkeyRegisterError,
    HotkeyService,
    WinHotkeyBackend,
)
from core.hotkey_spec import (
    MOD_ALT,
    MOD_CONTROL,
    MOD_NOREPEAT,
    MOD_SHIFT,
    MOD_WIN,
    HotkeyFormatError,
    format_hotkey,
    hotkeys_equal_ignoring_case,
    normalize_hotkey,
    parse_hotkey,
)
from windows import native_api


def test_parse_basic_hotkey():
    spec = parse_hotkey("CTRL+SHIFT+G")
    assert spec.modifiers == MOD_CONTROL | MOD_SHIFT
    assert spec.vk == ord("G")
    assert spec.key_name == "G"
    assert spec.registration_modifiers & MOD_NOREPEAT


@pytest.mark.parametrize(
    ("text", "canonical"),
    [
        ("ctrl + shift + g", "CTRL+SHIFT+G"),
        ("Control+Alt+F5", "CTRL+ALT+F5"),
        ("WIN+Shift+Space", "SHIFT+WIN+SPACE"),
        ("META+SHIFT+TAB", "SHIFT+WIN+TAB"),
        ("CTRL+PLUS", "CTRL+PLUS"),
        ("SHIFT+SEMICOLON", "SHIFT+SEMICOLON"),
    ],
)
def test_normalize_variants(text, canonical):
    assert normalize_hotkey(text) == canonical
    parsed = parse_hotkey(canonical)
    assert format_hotkey(parsed) == canonical


def test_format_uses_conventional_modifier_order():
    spec = parse_hotkey("WIN+SHIFT+ALT+CTRL+G")
    assert format_hotkey(spec) == "CTRL+ALT+SHIFT+WIN+G"


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "G",
        "CTRL",
        "CTRL+SHIFT",
        "CTRL+G+H",
        "CTRL+SHIFT+NOTAKEY",
        "CTRL+CTRL+G",
        "CTRL++",
        "HYPER+G",
    ],
)
def test_invalid_hotkeys_raise(bad):
    with pytest.raises(HotkeyFormatError):
        parse_hotkey(bad)


def test_equality_ignores_formatting():
    assert hotkeys_equal_ignoring_case("ctrl+shift+g", "CTRL+SHIFT+G")
    assert not hotkeys_equal_ignoring_case("CTRL+SHIFT+G", "CTRL+SHIFT+H")
    assert not hotkeys_equal_ignoring_case("bad", "CTRL+SHIFT+G")


def _take_free_hotkey():
    """Register an obscure hotkey and return it with the live backend."""
    letters = [f"F{n}" for n in range(13, 25)]
    last_error = None
    for key in letters:
        spec = f"CTRL+ALT+SHIFT+{key}"
        backend = WinHotkeyBackend()
        try:
            backend.start([parse_hotkey(spec)], lambda index: None)
        except HotkeyRegisterError as exc:
            last_error = exc
            backend.stop()
            continue
        return spec, backend
    pytest.skip(f"No free hotkey found for integration test: {last_error}")


@pytest.mark.skipif(not native_api.IS_WINDOWS, reason="Windows only")
def test_real_registration_and_collision():
    spec, first = _take_free_hotkey()
    second = WinHotkeyBackend()
    try:
        assert first.active
        with pytest.raises(HotkeyRegisterError) as info:
            second.start([parse_hotkey(spec)], lambda index: None)
        assert info.value.code == native_api.ERROR_HOTKEY_ALREADY_REGISTERED
        assert "already used" in str(info.value).lower()
    finally:
        second.stop()
        first.stop()


@pytest.mark.skipif(not native_api.IS_WINDOWS, reason="Windows only")
def test_backend_dispatches_hotkey_message():
    spec, backend = _take_free_hotkey()
    received = threading.Event()
    calls: list[int] = []

    backend.stop()
    backend = WinHotkeyBackend()
    backend.start([parse_hotkey(spec)], lambda index: (calls.append(index), received.set()))
    try:
        assert backend._thread_id
        native_api.user32.PostThreadMessageW(
            backend._thread_id, native_api.WM_HOTKEY, 1, 0
        )
        assert received.wait(2.0), "WM_HOTKEY was not dispatched"
        assert calls == [0]
    finally:
        backend.stop()


@pytest.mark.skipif(not native_api.IS_WINDOWS, reason="Windows only")
def test_backend_registers_two_hotkeys_and_stops_cleanly():
    spec, backend = _take_free_hotkey()
    backend.stop()
    backend = WinHotkeyBackend()
    second = "CTRL+ALT+SHIFT+F24" if "F24" not in spec else "CTRL+ALT+SHIFT+F23"
    try:
        backend.start([parse_hotkey(spec), parse_hotkey(second)], lambda index: None)
        assert backend.active
        backend.stop()
        assert not backend.active
        backend.stop()  # idempotent
    finally:
        backend.stop()


def test_service_reemits_signals():
    from PySide6.QtCore import QObject, Signal

    class FakeBackend:
        def __init__(self):
            self.active = False
            self.callback = None

        def start(self, hotkeys, on_hotkey):
            self.active = True
            self.callback = on_hotkey

        def stop(self):
            self.active = False

    backend = FakeBackend()
    service = HotkeyService(backend=backend)
    toggles = []
    cancels = []
    service.toggle_pressed.connect(lambda: toggles.append(True))
    service.cancel_pressed.connect(lambda: cancels.append(True))
    service.register("CTRL+SHIFT+G", "CTRL+SHIFT+X")
    assert backend.active
    backend.callback(0)
    backend.callback(1)
    backend.callback(7)  # out of range, must not crash
    assert toggles == [True]
    assert cancels == [True]


def test_service_rejects_invalid_hotkey():
    class FakeBackend:
        active = False

        def start(self, hotkeys, on_hotkey):
            raise AssertionError("must not be called")

        def stop(self):
            pass

    service = HotkeyService(backend=FakeBackend())
    with pytest.raises(HotkeyFormatError):
        service.register("NOPE", None)
