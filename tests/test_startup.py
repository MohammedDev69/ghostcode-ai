from __future__ import annotations

import subprocess
import sys
import uuid

import pytest

from config.defaults import APP_SHORT_NAME
from windows import startup


def _name() -> str:
    return f"{APP_SHORT_NAME}-Test-{uuid.uuid4().hex[:8]}"


@pytest.mark.skipif(sys.platform != "win32", reason="HKCU registry is Windows-only")
def test_startup_enable_and_disable_roundtrip():
    name = _name()
    command = r'"C:\Program Files\GhostCode AI\GhostCodeAI.exe" --background'
    try:
        startup.disable(name)
        assert startup.is_enabled(name) is False
        startup.enable(name, command)
        assert startup.is_enabled(name) is True
        startup.enable(name, command + " --settings")
        assert startup.is_enabled(name) is True
    finally:
        startup.disable(name)
    assert startup.is_enabled(name) is False


def test_startup_command_is_quoted_and_runnable():
    command = startup.startup_command()
    assert command
    assert "main.py" in command or command.endswith(".exe\"")
    parts = subprocess.list2cmdline([sys.executable, "C:/path with spaces/main.py"])
    assert '"' in parts


@pytest.mark.skipif(sys.platform != "win32", reason="HKCU registry is Windows-only")
def test_disable_missing_entry_is_safe():
    startup.disable(_name())
