"""Static privacy and privilege audit of the shipped source."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE_DIRS = ("app", "config", "core", "providers", "ui", "windows")
SOURCE_FILES = [ROOT / "main.py", *[path for folder in SOURCE_DIRS for path in (ROOT / folder).rglob("*.py")]]


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_no_admin_manifest_or_elevation_requests():
    forbidden = (
        "requireAdministrator",
        "highestAvailable",
        "requestedExecutionLevel level=\"require",
        "ShellExecuteW.*runas",
        "runas",
        "CreateService",
        "SeDebugPrivilege",
        "HKEY_LOCAL_MACHINE",
        "HKEY_CLASSES_ROOT",
    )
    for path in SOURCE_FILES:
        text = _text(path)
        for needle in forbidden:
            assert needle not in text, f"{path.name} contains forbidden privilege marker {needle!r}"


def test_manifest_is_as_invoker():
    manifest = (ROOT / "build" / "app.manifest").read_text(encoding="utf-8")
    assert 'level="asInvoker"' in manifest
    assert "requireAdministrator" not in manifest
    assert 'uiAccess="false"' in manifest


def test_no_hklm_registry_writes():
    for path in SOURCE_FILES:
        text = _text(path)
        assert "HKLM" not in text
        assert "HKEY_LOCAL_MACHINE" not in text


def test_no_dynamic_code_execution():
    pattern = re.compile(r"(?<![\w.])(exec|eval)\s*\(")
    for path in SOURCE_FILES:
        if path.name == "selftest.py":
            continue
        assert not pattern.search(_text(path)), f"{path} executes dynamic code"


def test_no_shell_or_process_execution_of_generated_code():
    forbidden = ("os.system(", "subprocess.Popen(", "subprocess.run(", "subprocess.call(", "shell=True")
    for path in SOURCE_FILES:
        text = _text(path)
        for needle in forbidden:
            assert needle not in text, f"{path} can spawn processes ({needle})"


def test_no_hardcoded_api_keys_or_provider_models():
    key_pattern = re.compile(r"sk-[A-Za-z0-9]{16,}")
    model_pattern = re.compile(r"\b(gpt-4|gpt-4o|claude-3|llama-3|deepseek-chat|mixtral-8x7b)\b", re.I)
    for path in SOURCE_FILES:
        text = _text(path)
        assert not key_pattern.search(text), f"Possible hardcoded key in {path}"
        assert not model_pattern.search(text), f"Hardcoded provider model in {path}"


def test_default_config_uses_token_harbor_free_model_only():
    from config.config_manager import default_config

    config = default_config()
    assert config.provider.base_url == "https://tokenharbor.ai/v1"
    assert config.provider.model == "deepseek-v4.1-flash:free"
    assert config.provider.api_key == ""
    assert config.general.start_with_windows is False


def test_secrets_are_git_ignored():
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".secrets/" in ignored
    assert "tokenharbor.key" in ignored
    assert ".env" in ignored


def test_no_hardcoded_token_harbor_key():
    key_pattern = re.compile(r"thk_(?:live|test)_[A-Za-z0-9_\-]{12,}")
    for path in SOURCE_FILES:
        assert not key_pattern.search(_text(path)), f"Token Harbor key material found in {path}"
    assert not key_pattern.search((ROOT / "README.md").read_text(encoding="utf-8"))


def test_keyboard_capture_is_session_gated_in_controller():
    text = _text(ROOT / "app" / "controller.py")
    # The hook is only created inside start_listening and always torn down.
    assert "capture.start()" in text
    assert "_stop_capture" in text
    assert "AppState.LISTENING" in text


def test_generated_code_is_never_passed_to_execution_helpers():
    for path in SOURCE_FILES:
        text = _text(path)
        assert "importlib" not in text or path.name == "selftest.py"
