"""Per-user startup registration (HKCU only)."""

from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

from config.defaults import APP_SHORT_NAME

log = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def startup_command() -> str:
    """Command line that launches GhostCode AI silently at login."""
    if getattr(sys, "frozen", False):
        parts = [sys.executable]
    else:
        python = Path(sys.executable)
        pythonw = python.with_name("pythonw.exe")
        parts = [str(pythonw if pythonw.exists() else python), str(Path(__file__).resolve().parents[1] / "main.py")]
    return subprocess.list2cmdline(parts)


def _winreg():
    import winreg

    return winreg


def is_enabled(name: str = APP_SHORT_NAME) -> bool:
    if sys.platform != "win32":
        return False
    winreg = _winreg()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            value, _kind = winreg.QueryValueEx(key, name)
            return bool(value)
    except FileNotFoundError:
        return False
    except OSError:
        log.exception("Could not read startup registration")
        return False


def enable(name: str = APP_SHORT_NAME, command: str | None = None) -> None:
    """Create or refresh the HKCU Run entry. No elevation is involved."""
    if sys.platform != "win32":
        raise OSError("Startup registration is only available on Windows")
    winreg = _winreg()
    command = command or startup_command()
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)
    log.info("Startup entry enabled")


def disable(name: str = APP_SHORT_NAME) -> None:
    if sys.platform != "win32":
        return
    winreg = _winreg()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, name)
        log.info("Startup entry disabled")
    except FileNotFoundError:
        return
    except OSError:
        log.exception("Could not remove startup registration")


def sync(enabled: bool, name: str = APP_SHORT_NAME) -> None:
    if enabled:
        enable(name)
    else:
        disable(name)
