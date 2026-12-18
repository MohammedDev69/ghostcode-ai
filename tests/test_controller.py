from __future__ import annotations

import pytest

from app.state_manager import AppState
from core.hotkey_manager import HotkeyRegisterError
from core.keyboard_capture import KeyboardCaptureError
from tests.fakes import default_test_config, make_bundle


@pytest.fixture
def bundle_factory(qapp, tmp_path):
    created = []

    def factory(**options):
        bundle = make_bundle(tmp_path, **options)
        created.append(bundle)
        return bundle

    yield factory
    for bundle in created:
        bundle.controller.shutdown()


def test_start_registers_hotkeys(bundle_factory):
    bundle = bundle_factory()
    bundle.controller.start()
    assert bundle.hotkey.registered
    assert bundle.hotkey.pairs == [("CTRL+SHIFT+G", "CTRL+SHIFT+X")]


def test_start_reports_hotkey_collision_without_crashing(bundle_factory):
    bundle = bundle_factory()
    bundle.hotkey.next_error = HotkeyRegisterError("hotkey in use", code=1409)
    bundle.controller.start()
    assert bundle.controller.hotkey_error
    assert any("Hotkeys unavailable" in item[0] for item in bundle.notifications)
    assert bundle.controller.state is AppState.IDLE


def test_keyboard_session_happy_path(bundle_factory):
    bundle = bundle_factory()
    controller = bundle.controller
    controller.start()
    bundle.hotkey.toggle_pressed.emit()
    assert controller.state is AppState.LISTENING
    assert bundle.capture.start_calls == 1
    assert bundle.password_watch.started
    assert any("Listening" in item[0] for item in bundle.notifications)

    bundle.capture.buffer.append("write a python function")
    bundle.hotkey.toggle_pressed.emit()
    assert controller.state is AppState.PROCESSING
    assert bundle.capture.stop_calls == 1
    assert not bundle.password_watch.started
    assert len(bundle.workers) == 1
    worker = bundle.workers[0]
    assert worker.request.user_text == "write a python function"
    assert worker.started

    worker.succeed("```python\ndef hello():\n    return 'hi'\n```", 37)
    assert controller.state is AppState.COMPLETED
    assert bundle.clipboard.set_calls[-1] == "def hello():\n    return 'hi'"
    assert controller.last_result == "def hello():\n    return 'hi'"
    assert controller.status_snapshot()["last_usage"] == 37
    assert any("37 tokens" in item[1] for item in bundle.notifications)
    assert any("Code ready" in item[0] for item in bundle.notifications)


def test_second_toggle_while_processing_does_not_start_another(bundle_factory):
    bundle = bundle_factory()
    bundle.controller.start()
    controller = bundle.controller
    bundle.hotkey.toggle_pressed.emit()
    bundle.capture.buffer.append("abc")
    bundle.hotkey.toggle_pressed.emit()
    count = len(bundle.workers)
    bundle.hotkey.toggle_pressed.emit()
    assert len(bundle.workers) == count
    assert controller.state is AppState.PROCESSING


def test_empty_keyboard_input_returns_to_idle(bundle_factory):
    bundle = bundle_factory()
    bundle.controller.start()
    controller = bundle.controller
    bundle.hotkey.toggle_pressed.emit()
    bundle.hotkey.toggle_pressed.emit()
    assert controller.state is AppState.IDLE
    assert bundle.workers == []
    assert any("Nothing captured" in item[0] for item in bundle.notifications)


def test_capture_start_failure_enters_error(bundle_factory):
    bundle = bundle_factory(capture_fail_start=True)
    controller = bundle.controller
    controller.start()
    controller.start_listening()
    assert controller.state is AppState.ERROR
    assert "simulated hook failure" in controller.last_error
    assert not bundle.password_watch.started


def test_clipboard_mode_sends_existing_clipboard(bundle_factory):
    bundle = bundle_factory(
        config=default_test_config(keyboard__input_mode="clipboard"),
        clipboard_text="clipboard request",
    )
    controller = bundle.controller
    controller.start()
    bundle.hotkey.toggle_pressed.emit()
    assert controller.state is AppState.PROCESSING
    assert bundle.workers[0].request.user_text == "clipboard request"
    assert bundle.capture.start_calls == 0


def test_clipboard_empty_enters_error_and_retry_rereads(bundle_factory):
    bundle = bundle_factory(
        config=default_test_config(keyboard__input_mode="clipboard"),
        clipboard_text=None,
    )
    controller = bundle.controller
    controller.start()
    bundle.hotkey.toggle_pressed.emit()
    assert controller.state is AppState.ERROR
    assert bundle.workers == []
    bundle.clipboard.text = "now there is text"
    controller.retry()
    assert controller.state is AppState.PROCESSING
    assert bundle.workers[0].request.user_text == "now there is text"


def test_clipboard_locked_enters_error(bundle_factory):
    bundle = bundle_factory(
        config=default_test_config(keyboard__input_mode="clipboard"),
        clipboard_fail_get=True,
    )
    bundle.controller.start()
    bundle.controller.toggle()
    assert bundle.controller.state is AppState.ERROR
    assert "locked" in bundle.controller.last_error


def test_selection_mode_copies_then_reads(bundle_factory):
    clipboard_holder = {}

    def send_copy():
        clipboard_holder["clipboard"].text = "selected snippet"

    bundle = bundle_factory(
        config=default_test_config(keyboard__input_mode="selection"),
        clipboard_text="old clipboard",
    )
    clipboard_holder["clipboard"] = bundle.clipboard
    bundle.controller._send_copy = send_copy
    bundle.controller.start()
    bundle.hotkey.toggle_pressed.emit()
    assert bundle.workers[0].request.user_text == "selected snippet"


def test_selection_mode_without_new_text_errors(bundle_factory):
    bundle = bundle_factory(
        config=default_test_config(keyboard__input_mode="selection"),
        clipboard_text="unchanged",
    )
    bundle.controller.start()
    bundle.controller.toggle()
    assert bundle.controller.state is AppState.ERROR
    assert "No selected text" in bundle.controller.last_error


def test_password_field_blocks_capture(bundle_factory):
    bundle = bundle_factory(password_on_start=True)
    controller = bundle.controller
    controller.start()
    controller.start_listening()
    assert controller.state is AppState.IDLE
    assert bundle.capture.stop_calls >= 1
    assert bundle.capture.buffer.text() == ""
    assert not bundle.password_watch.started
    assert any("password" in item[1].lower() for item in bundle.notifications)


def test_password_watch_aborts_active_session(bundle_factory):
    bundle = bundle_factory()
    controller = bundle.controller
    controller.start()
    controller.start_listening()
    assert controller.state is AppState.LISTENING
    # The watch emits through the controller's private signal in the real app.
    controller._password_detected_internal.emit()
    assert controller.state is AppState.IDLE
    assert bundle.capture.stop_calls >= 1
    assert bundle.capture.buffer.text() == ""
    assert not bundle.password_watch.started


def test_cancel_listening_discards_input(bundle_factory):
    bundle = bundle_factory()
    controller = bundle.controller
    controller.start()
    controller.start_listening()
    bundle.capture.buffer.append("sensitive words")
    controller.cancel()
    assert controller.state is AppState.IDLE
    assert bundle.capture.buffer.text() == ""
    assert controller.last_input == ""


def test_cancel_processing_ignores_late_result(bundle_factory):
    bundle = bundle_factory()
    controller = bundle.controller
    controller.start()
    controller.start_listening()
    bundle.capture.buffer.append("make code")
    controller.process_input()
    worker = bundle.workers[0]
    controller.cancel()
    assert controller.state is AppState.IDLE
    assert worker.cancel_calls == 1
    assert controller.last_input == ""
    worker.succeed("late result")
    assert controller.state is AppState.IDLE
    assert controller.last_result == ""
    assert bundle.clipboard.set_calls == []


def test_auth_failure_preserves_input_and_retry_works(bundle_factory):
    bundle = bundle_factory()
    controller = bundle.controller
    controller.start()
    controller.start_listening()
    bundle.capture.buffer.append("write code")
    controller.process_input()
    worker = bundle.workers[0]
    worker.fail("auth", "Authentication failed (401).", True)
    assert controller.state is AppState.ERROR
    assert controller.last_input == "write code"
    assert controller.last_result == ""
    assert any(item[2] == "error" for item in bundle.notifications)
    controller.retry()
    assert controller.state is AppState.PROCESSING
    assert len(bundle.workers) == 2
    assert bundle.workers[1].request.user_text == "write code"


def test_not_configured_provider_keeps_input_and_does_not_call_api(bundle_factory):
    config = default_test_config()
    config.provider.base_url = ""
    config.keyboard.input_mode = "clipboard"
    bundle = bundle_factory(config=config, clipboard_text="hello")
    controller = bundle.controller
    controller.start()
    controller.toggle()
    assert controller.state is AppState.ERROR
    assert "not configured" in controller.last_error.lower()
    assert controller.last_input == "hello"
    assert bundle.workers == []


def test_clipboard_failure_after_success_preserves_result_and_can_recopy(bundle_factory):
    bundle = bundle_factory(clipboard_fail_set=True)
    controller = bundle.controller
    controller.start()
    controller.start_listening()
    bundle.capture.buffer.append("request")
    controller.process_input()
    bundle.workers[0].succeed("print('code')")
    assert controller.state is AppState.ERROR
    assert controller.last_result == "print('code')"
    assert any("Copy Last Result" in item[1] for item in bundle.notifications)
    bundle.clipboard.fail_set = False
    controller.copy_last_result()
    assert bundle.clipboard.set_calls[-1] == "print('code')"


def test_copy_and_clear_actions(bundle_factory):
    bundle = bundle_factory()
    controller = bundle.controller
    controller.start()
    controller.start_listening()
    bundle.capture.buffer.append("x")
    controller.process_input()
    bundle.workers[0].succeed("value = 1")
    bundle.clipboard.text = "something else"
    controller.copy_last_result()
    assert bundle.clipboard.text == "value = 1"
    assert controller.last_result == "value = 1"
    controller.clear_last_result()
    assert controller.last_result == ""
    controller.start_listening()
    controller.clear_session()
    assert controller.state is AppState.IDLE


def test_session_result_history_is_bounded_and_copyable(bundle_factory):
    bundle = bundle_factory()
    controller = bundle.controller
    controller.start()
    for index in range(12):
        controller.start_listening()
        bundle.capture.buffer.append(f"request {index}")
        controller.process_input()
        bundle.workers[-1].succeed(f"code_{index}")
    history = controller.result_history
    assert len(history) == 10
    assert history[0].code == "code_11"
    assert history[-1].code == "code_2"
    snapshot = controller.status_snapshot()
    assert len(snapshot["result_history"]) == 10
    assert snapshot["result_history"][0]["characters"] == len("code_11")
    controller.copy_result_at(0)
    assert bundle.clipboard.text == "code_11"
    controller.clear_result_history()
    assert controller.result_history == []
    assert controller.status_snapshot()["result_history"] == []


def test_clipboard_preview_can_cancel_before_sending(bundle_factory):
    bundle = bundle_factory(config=default_test_config(keyboard__input_mode="clipboard"), clipboard_text="sensitive text")
    controller = bundle.controller
    controller.start()
    seen = []
    controller.set_input_preview_callback(lambda text, source: seen.append((text, source)) or False)
    controller.toggle()
    assert seen == [("sensitive text", "clipboard")]
    assert bundle.workers == []
    assert controller.state is AppState.IDLE
    assert any("not sent" in item[1].lower() for item in bundle.notifications)

    controller.set_input_preview_callback(lambda text, source: True)
    controller.toggle()
    assert controller.state is AppState.PROCESSING
    assert bundle.workers[0].request.user_text == "sensitive text"


def test_update_config_persists_and_reloads_hotkeys(bundle_factory):
    bundle = bundle_factory()
    controller = bundle.controller
    controller.start()
    new_config = controller.config.model_copy(deep=True)
    new_config.keyboard.global_hotkey = "CTRL+ALT+J"
    new_config.keyboard.cancel_hotkey = "CTRL+ALT+K"
    new_config.general.enable_notifications = False
    controller.update_config(new_config)
    assert bundle.manager.saved
    assert bundle.hotkey.registered
    assert bundle.hotkey.pairs[-1] == ("CTRL+ALT+J", "CTRL+ALT+K")
    assert controller.config.general.enable_notifications is False
    assert controller.notifications.enabled is False


def test_update_config_hotkey_collision_rolls_back(bundle_factory):
    bundle = bundle_factory()
    controller = bundle.controller
    controller.start()
    old_pairs = list(bundle.hotkey.pairs)
    new_config = controller.config.model_copy(deep=True)
    new_config.keyboard.global_hotkey = "CTRL+ALT+J"
    new_config.keyboard.cancel_hotkey = "CTRL+ALT+K"
    bundle.hotkey.next_error = HotkeyRegisterError("taken", code=1409)
    with pytest.raises(HotkeyRegisterError):
        controller.update_config(new_config)
    assert bundle.hotkey.pairs[-2:] == old_pairs + [old_pairs[-1]]
    assert bundle.hotkey.registered
    assert not bundle.manager.saved
    assert controller.config.keyboard.global_hotkey == "CTRL+SHIFT+G"


def test_update_config_save_failure_rolls_back(bundle_factory):
    bundle = bundle_factory(fail_save=True)
    controller = bundle.controller
    controller.start()
    new_config = controller.config.model_copy(deep=True)
    new_config.keyboard.global_hotkey = "CTRL+ALT+J"
    with pytest.raises(Exception):
        controller.update_config(new_config)
    assert controller.config.keyboard.global_hotkey == "CTRL+SHIFT+G"
    assert bundle.hotkey.registered


def test_startup_sync_is_called_on_change(bundle_factory, monkeypatch):
    bundle = bundle_factory()
    calls = []
    import app.controller as controller_module

    monkeypatch.setattr(controller_module.startup, "sync", lambda enabled: calls.append(enabled))
    controller = bundle.controller
    controller.start()
    new_config = controller.config.model_copy(deep=True)
    new_config.general.start_with_windows = True
    controller.update_config(new_config)
    assert calls == [True]


def test_retry_from_completed_resends_last_input(bundle_factory):
    bundle = bundle_factory()
    controller = bundle.controller
    controller.start()
    controller.start_listening()
    bundle.capture.buffer.append("repeat me")
    controller.process_input()
    bundle.workers[0].succeed("print(1)")
    assert controller.state is AppState.COMPLETED
    controller.retry()
    assert controller.state is AppState.PROCESSING
    assert len(bundle.workers) == 2
    assert bundle.workers[1].request.user_text == "repeat me"


def test_shutdown_stops_capture_and_worker(bundle_factory):
    bundle = bundle_factory()
    controller = bundle.controller
    controller.start()
    controller.start_listening()
    bundle.capture.buffer.append("x")
    controller.process_input()
    worker = bundle.workers[0]
    controller.shutdown()
    assert not bundle.hotkey.registered
    assert worker.cancel_calls == 1
    controller.shutdown()  # idempotent


def test_status_snapshot_reflects_configuration(bundle_factory):
    bundle = bundle_factory()
    controller = bundle.controller
    controller.start()
    snapshot = controller.status_snapshot()
    assert snapshot["state"] == "idle"
    assert snapshot["model"] == "test-model"
    assert snapshot["hotkey"] == "CTRL+SHIFT+G"
    assert snapshot["input_mode"] == "keyboard"
    assert snapshot["has_result"] is False
