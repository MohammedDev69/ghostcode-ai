"""Headless diagnostics for development, packaging verification and support.

``GhostCodeAI.exe --selftest`` exercises the Windows-facing pieces that cannot
be unit-tested in a plain CI container and writes a JSON report.  It never
touches the real configuration, API key, or network.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import sys
import tempfile
import time
from pathlib import Path

from config.config_manager import AppConfig, ConfigManager
from config.defaults import APP_VERSION, DEFAULT_SYSTEM_PROMPT
from core.clipboard_manager import ClipboardError, ClipboardManager
from core.code_extractor import extract_code
from core.hotkey_manager import HotkeyRegisterError, WinHotkeyBackend
from core.hotkey_spec import normalize_hotkey, parse_hotkey
from core.keyboard_capture import KeyboardCapture
from windows.dpapi import DPAPIError, protect_text, unprotect_text
from windows.password_detection import is_focused_element_password

log = logging.getLogger(__name__)


def _check(results: list[dict], name: str, func) -> None:
    started = time.perf_counter()
    try:
        detail = func()
        results.append(
            {
                "name": name,
                "ok": True,
                "detail": detail if isinstance(detail, (str, int, float, bool)) or detail is None else str(detail),
                "ms": round((time.perf_counter() - started) * 1000, 1),
            }
        )
    except Exception as exc:  # noqa: BLE001 - report every failure
        results.append(
            {
                "name": name,
                "ok": False,
                "detail": f"{type(exc).__name__}: {exc}",
                "ms": round((time.perf_counter() - started) * 1000, 1),
            }
        )


def run_selftest() -> dict:
    results: list[dict] = []

    _check(results, "python", lambda: f"{platform.python_version()} ({platform.architecture()[0]})")
    _check(
        results,
        "elevation",
        lambda: "elevated shell (the app itself requests asInvoker)"
        if _is_elevated()
        else "standard user token",
    )

    def dpapi_roundtrip() -> str:
        text = "ghostcode-selftest-🔑-\u00e9\u00e8"
        restored = unprotect_text(protect_text(text))
        if restored != text:
            raise RuntimeError("DPAPI round-trip mismatch")
        return "encrypted and decrypted with the current user key"

    _check(results, "dpapi", dpapi_roundtrip)

    def config_roundtrip() -> str:
        with tempfile.TemporaryDirectory(prefix="ghostcode-selftest-") as folder:
            manager = ConfigManager(Path(folder))
            config = AppConfig()
            # Use a custom provider so this checks DPAPI persistence, which is
            # intentionally not used for Token Harbor keys.
            config.provider.base_url = "https://selftest.example.com/v1"
            config.provider.model = "selftest-model"
            config.provider.api_key = "selftest-placeholder-value"
            config.generation.system_prompt = DEFAULT_SYSTEM_PROMPT
            manager.save(config)
            raw = (Path(folder) / "config.json").read_text(encoding="utf-8")
            if "selftest-placeholder-value" in raw:
                raise RuntimeError("API key was written in plaintext")
            loaded = manager.load()
            if loaded.provider.api_key != "selftest-placeholder-value":
                raise RuntimeError("API key did not survive DPAPI round-trip")
            return "encrypted config persisted and reloaded"
    _check(results, "configuration", config_roundtrip)

    def extraction() -> str:
        fenced = "Here you go:\n```python\nprint('hi')\n```\n"
        if extract_code(fenced, "auto") != "print('hi')":
            raise RuntimeError("fenced extraction failed")
        if extract_code("print('plain')", "auto") != "print('plain')":
            raise RuntimeError("plain extraction failed")
        return "fence and plain extraction OK"
    _check(results, "code_extractor", extraction)

    def hotkey() -> str:
        spec = "CTRL+ALT+SHIFT+F13"
        normalized = normalize_hotkey(spec)
        parse_hotkey(normalized)
        backend = WinHotkeyBackend()
        try:
            backend.start([parse_hotkey(spec)], lambda index: None)
            if not backend.active:
                raise RuntimeError("backend did not become active")
        finally:
            backend.stop()
        return f"{normalized} registered as a standard user, then released"
    _check(results, "global_hotkey", hotkey)

    def keyboard_hook() -> str:
        capture = KeyboardCapture(max_chars=1000)
        capture.start()
        if not capture.active:
            raise RuntimeError("hook did not activate")
        time.sleep(0.05)
        capture.stop()
        if capture.active:
            raise RuntimeError("hook did not stop")
        return "WH_KEYBOARD_LL installed and removed"
    _check(results, "keyboard_capture", keyboard_hook)

    def clipboard() -> str:
        manager = ClipboardManager(retries=12, delay=0.02)
        previous = None
        try:
            previous = manager.get_text()
        except ClipboardError:
            previous = None
        text = "GhostCode selftest\nline two • \u00e9"
        manager.set_text(text)
        restored = manager.get_text()
        if restored is None or restored.replace("\r\n", "\n") != text:
            raise RuntimeError("clipboard round-trip mismatch")
        if previous is not None:
            try:
                manager.set_text(previous)
            except ClipboardError:
                pass
        return "Unicode multiline round-trip OK (previous clipboard restored)"
    _check(results, "clipboard", clipboard)

    def password_detection() -> str:
        result = is_focused_element_password()
        if result is None:
            return "UI Automation unavailable/uncertain (clipboard mode remains the safe alternative)"
        return f"UI Automation available (focused control is password={result})"
    _check(results, "password_detection", password_detection)

    def data_dir() -> str:
        manager = ConfigManager()
        manager.ensure_dirs()
        probe = manager.data_dir / ".selftest-write"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return str(manager.data_dir)
    _check(results, "data_directory", data_dir)

    ok = all(item["ok"] for item in results)
    report = {
        "app": "GhostCode AI",
        "version": APP_VERSION,
        "frozen": bool(getattr(sys, "frozen", False)),
        "executable": sys.executable,
        "os": platform.platform(),
        "ok": ok,
        "checks": results,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    return report


def write_report(report: dict, path: Path | None = None) -> Path:
    if path is None:
        path = ConfigManager.default_data_dir() / "selftest.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def _is_elevated() -> bool:
    if os.name != "nt":
        return False
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False
