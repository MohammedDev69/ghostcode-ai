from __future__ import annotations

import pytest
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QLineEdit

from app.state_manager import AppState
from core.hotkey_spec import parse_hotkey
from tests.fakes import make_bundle
from ui.settings_window import SettingsWindow
from ui.widgets.status_window import StatusWindow


@pytest.fixture
def window_bundle(qapp, tmp_path):
    bundle = make_bundle(tmp_path)
    bundle.controller.start()
    yield bundle
    bundle.controller.shutdown()


def test_settings_window_populates_window_bundle(window_bundle, tmp_path):
    window = SettingsWindow(window_bundle.controller, tmp_path)
    try:
        assert window.model.text() == "test-model"
        assert window.base_url.text() == "https://api.test/v1"
        assert window.api_key.text() == "sk-test-key-1234567890"
        assert window.api_key.echoMode() == QLineEdit.EchoMode.Password
        assert "CODE" in window.prompt_edit.toPlainText().upper()
        assert window.strategy.currentData() == "auto"
        assert window.input_mode.currentData() == "keyboard"
        assert window.nav.count() == 6
    finally:
        window.shutdown()
        window.hide()


def test_settings_collects_values(window_bundle, tmp_path):
    window = SettingsWindow(window_bundle.controller, tmp_path)
    try:
        window.model.setText("other-model")
        window.temperature.setValue(0.7)
        window.max_tokens.setValue(2048)
        window.timeout.setValue(45)
        window.advanced_timeout.setValue(45)  # synced view of the same value
        window.input_mode.setCurrentIndex(window.input_mode.findData("clipboard"))
        window.disable_capture.setChecked(True)
        window.headers_edit.setPlainText("HTTP-Referer: https://example.com")
        config = window._collect()
        assert config.provider.model == "other-model"
        assert config.generation.temperature == 0.7
        assert config.generation.max_tokens == 2048
        assert config.generation.timeout_seconds == 45
        assert config.keyboard.input_mode == "clipboard"
        assert config.privacy.disable_input_capture is True
        assert config.provider.headers == {"HTTP-Referer": "https://example.com"}
        assert parse_hotkey(config.keyboard.global_hotkey).vk == ord("G")
    finally:
        window.shutdown()
        window.hide()


def test_settings_save_updates_controller(window_bundle, tmp_path):
    window = SettingsWindow(window_bundle.controller, tmp_path)
    try:
        window.base_url.setText("https://new.example.com/v1")
        window.global_hotkey.setKeySequence(QKeySequence("Ctrl+Alt+J"))
        window.save_button.click()
        assert window_bundle.manager.saved
        saved = window_bundle.manager.saved[-1]
        assert saved.provider.base_url == "https://new.example.com/v1"
        assert saved.keyboard.global_hotkey == "CTRL+ALT+J"
        assert window_bundle.controller.config.provider.base_url == "https://new.example.com/v1"
        assert window_bundle.hotkey.pairs[-1][0] == "CTRL+ALT+J"
    finally:
        window.shutdown()
        window.hide()


def test_settings_rejects_invalid_header(window_bundle, tmp_path):
    window = SettingsWindow(window_bundle.controller, tmp_path)
    try:
        window.headers_edit.setPlainText("this line has no colon")
        window.save_button.click()
        assert not window_bundle.manager.saved
        assert "colon" in window.error_label.text() or "Header" in window.error_label.text()
        assert window.error_label.isVisibleTo(window)
    finally:
        window.shutdown()
        window.hide()


def test_settings_rejects_identical_hotkeys(window_bundle, tmp_path):
    window = SettingsWindow(window_bundle.controller, tmp_path)
    try:
        window.cancel_hotkey.setKeySequence(QKeySequence("Ctrl+Shift+G"))
        window.save_button.click()
        assert not window_bundle.manager.saved
        assert "different" in window.error_label.text()
    finally:
        window.shutdown()
        window.hide()


def test_settings_reports_hotkey_collision(window_bundle, tmp_path):
    from core.hotkey_manager import HotkeyRegisterError

    window = SettingsWindow(window_bundle.controller, tmp_path)
    try:
        window.global_hotkey.setKeySequence(QKeySequence("Ctrl+Alt+L"))
        window_bundle.hotkey.next_error = HotkeyRegisterError("already in use", code=1409)
        window.save_button.click()
        assert not window_bundle.manager.saved
        assert "already in use" in window.error_label.text()
    finally:
        window.shutdown()
        window.hide()


def test_settings_close_hides_not_quits(window_bundle, tmp_path):
    window = SettingsWindow(window_bundle.controller, tmp_path)
    window.show()
    window.close()
    assert window.isVisible() is False
    assert window_bundle.controller.state is AppState.IDLE
    window.show_window()
    assert window.isVisible() is True
    window.hide()
    window.shutdown()


def test_settings_window_disables_key_for_tokenharbor(tmp_path):
    from config.config_manager import AppConfig
    from tests.fakes import make_bundle

    bundle = make_bundle(tmp_path, config=AppConfig())
    bundle.controller.start()
    window = SettingsWindow(bundle.controller, tmp_path)
    try:
        assert window.base_url.text() == "https://tokenharbor.ai/v1"
        assert window.model.text() == "deepseek-v4.1-flash:free"
        assert window.api_key.isEnabled() is False
        assert "Token Harbor" in window.key_source.text()
        config = window._collect()
        assert config.provider.model == "deepseek-v4.1-flash:free"
        assert config.provider.api_key == ""
    finally:
        window.shutdown()
        window.hide()
        bundle.controller.shutdown()


def test_settings_notification_preferences_roundtrip(window_bundle, tmp_path):
    window = SettingsWindow(window_bundle.controller, tmp_path)
    try:
        window.notification_duration.setValue(9)
        window.notification_sound.setChecked(True)
        window.confirm_clipboard.setChecked(False)
        config = window._collect()
        assert config.general.notification_duration_seconds == 9
        assert config.general.notification_sound is True
        assert config.general.confirm_clipboard_input is False
    finally:
        window.shutdown()
        window.hide()


def test_clipboard_preview_dialog_renders_and_accepts(qapp):
    from PySide6.QtWidgets import QDialog

    from ui.preview_dialog import ClipboardPreviewDialog

    dialog = ClipboardPreviewDialog("print('hi')", "clipboard")
    try:
        assert "print('hi')" in dialog.preview.toPlainText()
        assert "characters" in dialog.details.text()
        dialog.accept()
        assert dialog.result() == QDialog.DialogCode.Accepted
    finally:
        dialog.close()


def test_status_window_reflects_states(qapp):
    window = StatusWindow()
    try:
        window.update_snapshot(
            {
                "state": "listening",
                "state_label": "Listening",
                "model": "m",
                "input_mode": "keyboard",
                "hotkey": "CTRL+SHIFT+G",
                "has_result": False,
                "result_preview": "",
                "last_error": "",
            }
        )
        assert "LISTENING" in window.state_chip.text()
        assert "m" in window.details.text()
        window.update_snapshot(
            {
                "state": "error",
                "state_label": "Error",
                "model": "m",
                "input_mode": "keyboard",
                "hotkey": "CTRL+SHIFT+G",
                "has_result": False,
                "result_preview": "",
                "last_error": "Provider unreachable",
            }
        )
        assert window.error_label.isVisibleTo(window)
        assert "Provider unreachable" in window.error_label.text()
        assert window.cancel_button.isEnabled() is False
    finally:
        window.close()
