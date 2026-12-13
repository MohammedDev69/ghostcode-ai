from __future__ import annotations

import ctypes
import time

import pytest

from core.keyboard_capture import (
    CaptureBuffer,
    KeyboardCapture,
    KeyboardCaptureError,
    KeyTranslator,
)
from windows import native_api


def test_buffer_append_and_text():
    buffer = CaptureBuffer(100)
    buffer.append("Hello")
    buffer.append(" world")
    assert buffer.text() == "Hello world"
    assert len(buffer) == 11


def test_buffer_backspace_removes_last_chunk():
    buffer = CaptureBuffer(100)
    buffer.append("abc")
    buffer.backspace()
    assert buffer.text() == "ab"
    buffer.backspace()
    buffer.backspace()
    buffer.backspace()
    assert buffer.text() == ""


def test_buffer_unicode_backspace_removes_composed_character():
    buffer = CaptureBuffer(100)
    buffer.append("e\u0301")  # e + combining acute as one captured chunk
    buffer.append("x")
    buffer.backspace()
    buffer.backspace()
    assert buffer.text() == ""


def test_buffer_newlines_and_spaces():
    buffer = CaptureBuffer(100)
    buffer.append("line 1")
    buffer.append("\n")
    buffer.append("line 2\tend")
    assert buffer.text() == "line 1\nline 2\tend"


def test_buffer_limit_and_truncation_flag():
    buffer = CaptureBuffer(5)
    buffer.append("abcdefgh")
    assert buffer.text() == "abcde"
    assert buffer.truncated is True
    buffer.append("more")
    assert buffer.text() == "abcde"


def test_buffer_clear():
    buffer = CaptureBuffer()
    buffer.append("secret")
    buffer.clear()
    assert buffer.text() == ""
    assert len(buffer) == 0
    assert buffer.truncated is False


def test_buffer_zero_limit_is_safe():
    buffer = CaptureBuffer(0)
    buffer.append("abc")
    assert buffer.text() == ""


def _state_with(shift: bool = False):
    state = (ctypes.c_ubyte * 256)()
    if shift:
        state[native_api.VK_SHIFT] = 0x80
    return state


def _layout():
    return int(native_api.user32.GetKeyboardLayout(0) or 0)


@pytest.mark.skipif(not native_api.IS_WINDOWS, reason="Windows only")
def test_translator_returns_space():
    translator = KeyTranslator()
    scan = native_api.user32.MapVirtualKeyW(native_api.VK_SPACE, 0)
    text = translator.translate(
        native_api.VK_SPACE,
        scan,
        _state_with(),
        _layout(),
        ctrl=False,
        alt=False,
        win=False,
    )
    assert text == " "


@pytest.mark.skipif(not native_api.IS_WINDOWS, reason="Windows only")
def test_translator_ignores_modifiers_and_shortcuts():
    translator = KeyTranslator()
    scan = native_api.user32.MapVirtualKeyW(ord("G"), 0)
    assert (
        translator.translate(
            ord("G"), scan, _state_with(), _layout(), ctrl=True, alt=False, win=False
        )
        == ""
    )
    assert (
        translator.translate(
            ord("G"), scan, _state_with(), _layout(), ctrl=False, alt=True, win=False
        )
        == ""
    )
    assert (
        translator.translate(
            ord("G"), scan, _state_with(), _layout(), ctrl=False, alt=False, win=True
        )
        == ""
    )
    assert (
        translator.translate(
            native_api.VK_SHIFT,
            native_api.user32.MapVirtualKeyW(native_api.VK_SHIFT, 0),
            _state_with(shift=True),
            _layout(),
            ctrl=False,
            alt=False,
            win=False,
        )
        == ""
    )


@pytest.mark.skipif(not native_api.IS_WINDOWS, reason="Windows only")
def test_translator_backspace_enter_and_navigation():
    translator = KeyTranslator()
    assert (
        translator.translate(
            native_api.VK_BACK, 0, _state_with(), _layout(), ctrl=False, alt=False, win=False
        )
        == "\b"
    )
    assert (
        translator.translate(
            native_api.VK_RETURN, 0, _state_with(), _layout(), ctrl=False, alt=False, win=False
        )
        == "\n"
    )
    for vk in (native_api.VK_TAB, native_api.VK_LEFT, native_api.VK_DELETE):
        assert (
            translator.translate(
                vk, 0, _state_with(), _layout(), ctrl=False, alt=False, win=False
            )
            == ""
        )


@pytest.mark.skipif(not native_api.IS_WINDOWS, reason="Windows only")
def test_translator_altgr_is_allowed():
    translator = KeyTranslator()
    scan = native_api.user32.MapVirtualKeyW(native_api.VK_SPACE, 0)
    text = translator.translate(
        native_api.VK_SPACE,
        scan,
        _state_with(),
        _layout(),
        ctrl=True,
        alt=True,
        win=False,
    )
    assert text == " "


@pytest.mark.skipif(not native_api.IS_WINDOWS, reason="Windows only")
def test_dead_keys_are_composed_without_touching_foreground_state(monkeypatch):
    translator = KeyTranslator()
    monkeypatch.setattr(native_api, "translate_key", lambda *args: ("\u00b4", True))
    assert (
        translator.translate(
            ord("E"), 0, _state_with(), 0, ctrl=False, alt=False, win=False
        )
        == ""
    )
    monkeypatch.setattr(native_api, "translate_key", lambda *args: ("e", False))
    assert (
        translator.translate(
            ord("E"), 0, _state_with(), 0, ctrl=False, alt=False, win=False
        )
        == "\u00e9"
    )
    assert translator.pending_dead == ""


@pytest.mark.skipif(not native_api.IS_WINDOWS, reason="Windows only")
def test_activation_hotkey_is_not_captured():
    from core.hotkey_spec import parse_hotkey

    translator = KeyTranslator([parse_hotkey("SHIFT+SPACE")])
    scan = native_api.user32.MapVirtualKeyW(native_api.VK_SPACE, 0)
    assert (
        translator.translate(
            native_api.VK_SPACE,
            scan,
            _state_with(shift=True),
            _layout(),
            ctrl=False,
            alt=False,
            win=False,
            shift=True,
        )
        == ""
    )
    assert (
        translator.translate(
            native_api.VK_SPACE,
            scan,
            _state_with(),
            _layout(),
            ctrl=False,
            alt=False,
            win=False,
            shift=False,
        )
        == " "
    )


@pytest.mark.skipif(not native_api.IS_WINDOWS, reason="Windows only")
def test_real_hook_installs_and_removes():
    capture = KeyboardCapture(max_chars=1000)
    try:
        capture.start()
        assert capture.active
        with pytest.raises(KeyboardCaptureError):
            capture.start()
        time.sleep(0.05)
    finally:
        text = capture.stop()
    assert capture.active is False
    assert text == ""


@pytest.mark.skipif(not native_api.IS_WINDOWS, reason="Windows only")
def test_hook_install_failure_is_reported(monkeypatch):
    monkeypatch.setattr(native_api.user32, "SetWindowsHookExW", lambda *args: 0)
    monkeypatch.setattr(native_api, "last_error", lambda: (5, "Access is denied (simulated)"))
    capture = KeyboardCapture()
    with pytest.raises(KeyboardCaptureError) as info:
        capture.start()
    assert "simulated" in str(info.value)
    assert capture.active is False


@pytest.mark.skipif(not native_api.IS_WINDOWS, reason="Windows only")
def test_cancel_clears_buffer():
    capture = KeyboardCapture()
    capture.buffer.append("top secret")
    try:
        capture.start()
        capture.cancel()
    finally:
        capture.stop()
    assert capture.buffer.text() == ""
