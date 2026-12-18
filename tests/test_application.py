from __future__ import annotations

import pytest
from PySide6.QtWidgets import QMessageBox

from app.application import Application
from tests.fakes import make_bundle
from ui.tray_manager import TrayManager


def test_tray_menu_reflects_states(qapp, monkeypatch):
    monkeypatch.setattr(TrayManager, "is_available", lambda self: True)
    tray = TrayManager()
    try:
        tray.update(
            {
                "state": "idle",
                "model": "m",
                "input_mode": "keyboard",
                "hotkey": "CTRL+SHIFT+G",
                "has_result": False,
                "has_input": False,
                "capture_length": 0,
            }
        )
        assert tray.start_action.isEnabled()
        assert not tray.process_action.isEnabled()
        assert not tray.copy_action.isEnabled()
        assert not tray.cancel_action.isEnabled()
        tray.update(
            {
                "state": "listening",
                "model": "m",
                "input_mode": "keyboard",
                "hotkey": "CTRL+SHIFT+G",
                "has_result": True,
                "has_input": True,
                "capture_length": 12,
            }
        )
        assert tray.process_action.isEnabled()
        assert tray.cancel_action.isEnabled()
        assert tray.copy_action.isEnabled()
        assert "12 chars" in tray.status_action.text()
        tray.update(
            {
                "state": "error",
                "model": "m",
                "input_mode": "clipboard",
                "hotkey": "CTRL+SHIFT+G",
                "has_result": False,
                "has_input": False,
                "capture_length": 0,
            }
        )
        assert tray.retry_action.isEnabled()
        assert tray.start_action.isEnabled()
        assert "Process Clipboard" in tray.start_action.text()
    finally:
        tray.hide()


def test_tray_recent_results_menu(qapp, monkeypatch):
    monkeypatch.setattr(TrayManager, "is_available", lambda self: True)
    tray = TrayManager()
    copied = []
    tray.copy_history.connect(copied.append)
    try:
        tray.update(
            {
                "state": "idle",
                "model": "m",
                "input_mode": "keyboard",
                "hotkey": "CTRL+SHIFT+G",
                "has_result": True,
                "has_input": False,
                "capture_length": 0,
                "result_history": [
                    {"index": 0, "time": "12:00:00", "characters": 22, "preview": "print('hi')", "source": "keyboard", "usage": 10},
                    {"index": 1, "time": "11:59:00", "characters": 10, "preview": "old", "source": "keyboard", "usage": None},
                ],
            }
        )
        actions = tray.history_menu.actions()
        assert len(actions) == 2
        actions[0].trigger()
        assert copied == [0]
        tray.update({**tray._snapshot, "result_history": []})
        assert len(tray.history_menu.actions()) == 1
        assert tray.history_menu.actions()[0].isEnabled() is False
    finally:
        tray.hide()


def test_application_wires_without_showing_windows(qapp, tmp_path, monkeypatch):
    bundle = make_bundle(tmp_path)
    controller = bundle.controller
    monkeypatch.setattr(TrayManager, "is_available", lambda self: True)
    monkeypatch.setattr(QMessageBox, "warning", lambda *args, **kwargs: None)
    application = Application(qapp, controller, bundle.manager)
    try:
        application.start(show_settings=False)
        assert application._settings is None
        assert controller.state.value == "idle"
        application.open_settings()
        assert application._settings is not None
        assert controller.state.value == "idle"
        controller.notifications.notify("Test", "visible card", "success")
        qapp.processEvents()
        assert application._toasts.active >= 1
    finally:
        application.shutdown()
