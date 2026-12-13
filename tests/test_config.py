from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from config.config_manager import (
    AppConfig,
    ConfigError,
    ConfigManager,
    GeneralSettings,
    KeyboardSettings,
    ProviderSettings,
    default_config,
)
from core.hotkey_spec import HotkeyFormatError


def test_defaults_are_valid():
    config = default_config()
    assert config.keyboard.global_hotkey == "CTRL+SHIFT+G"
    assert config.keyboard.cancel_hotkey == "CTRL+SHIFT+X"
    assert config.keyboard.input_mode == "keyboard"
    assert config.general.start_with_windows is False
    assert config.general.use_system_notifications is False
    assert config.provider.api_key == ""
    assert config.provider.base_url == "https://tokenharbor.ai/v1"
    assert config.provider.model == "deepseek-v4.1-flash:free"
    assert config.generation.temperature == 0.7
    assert config.generation.max_tokens == 1024


def test_api_key_is_excluded_from_model_dump():
    provider = ProviderSettings(api_key="sk-secret-value")
    assert "api_key" not in provider.model_dump()
    assert "sk-secret-value" not in json.dumps(provider.model_dump())


def test_base_url_is_trimmed_and_normalised():
    assert ProviderSettings(base_url="https://example.com/v1/").base_url == "https://example.com/v1"


@pytest.mark.parametrize(
    "url",
    ["ftp://example.com/v1", "example.com/v1", "https://", "https://user:pass@example.com/v1"],
)
def test_bad_base_urls_are_rejected(url):
    with pytest.raises(ValidationError):
        ProviderSettings(base_url=url)


def test_header_injection_is_rejected():
    with pytest.raises(ValidationError):
        ProviderSettings(headers={"X-Test": "value\r\nInjected: yes"})
    with pytest.raises(ValidationError):
        ProviderSettings(headers={"Bad Name": "value"})
    assert ProviderSettings(headers={"HTTP-Referer": "https://x"}).headers


def test_invalid_hotkey_is_rejected():
    with pytest.raises((ValidationError, HotkeyFormatError, ValueError)):
        KeyboardSettings(global_hotkey="not a hotkey")


def test_hotkeys_are_canonicalised():
    keyboard = KeyboardSettings(global_hotkey="ctrl + shift + g")
    assert keyboard.global_hotkey == "CTRL+SHIFT+G"


def test_identical_hotkeys_are_made_unique():
    config = AppConfig(
        keyboard=KeyboardSettings(global_hotkey="CTRL+SHIFT+G", cancel_hotkey="CTRL+SHIFT+G")
    )
    assert config.keyboard.cancel_hotkey != config.keyboard.global_hotkey


def test_bad_input_mode_rejected():
    with pytest.raises(ValidationError):
        KeyboardSettings(input_mode="telepathy")


def test_save_and_load_roundtrip(tmp_path: Path):
    manager = ConfigManager(tmp_path / "data")
    config = AppConfig(
        general=GeneralSettings(enable_notifications=False, show_window_during_processing=True),
        provider=ProviderSettings(
            base_url="https://api.example.com/v1",
            api_key="sk-test-1234567890",
            model="test-model",
            headers={"HTTP-Referer": "https://example.com"},
        ),
        keyboard=KeyboardSettings(global_hotkey="CTRL+ALT+J", cancel_hotkey="CTRL+ALT+K"),
    )
    manager.save(config)
    assert (tmp_path / "data" / "config.json").exists()
    raw = (tmp_path / "data" / "config.json").read_text(encoding="utf-8")
    assert "sk-test-1234567890" not in raw
    assert "api_key_dpapi" in raw
    loaded = manager.load()
    assert loaded.provider.api_key == "sk-test-1234567890"
    assert loaded.provider.base_url == "https://api.example.com/v1"
    assert loaded.general.enable_notifications is False
    assert loaded.keyboard.global_hotkey == "CTRL+ALT+J"
    assert loaded.provider.headers == {"HTTP-Referer": "https://example.com"}


def test_empty_key_is_saved_as_empty(tmp_path: Path):
    manager = ConfigManager(tmp_path)
    manager.save(AppConfig())
    raw = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert raw["provider"]["api_key_dpapi"] == ""
    assert manager.load().provider.api_key == ""


def test_corrupt_json_is_quarantined(tmp_path: Path):
    path = tmp_path / "config.json"
    path.write_text("{not json", encoding="utf-8")
    manager = ConfigManager(tmp_path)
    config = manager.load()
    assert config == AppConfig()
    assert manager.last_warnings
    assert not path.exists()
    assert list(tmp_path.glob("config.corrupt-*.json"))


def test_invalid_section_is_reset_but_others_survive(tmp_path: Path):
    data = {
        "general": {"launch_minimized": "definitely-not-a-bool"},
        "keyboard": {"global_hotkey": "CTRL+SHIFT+G", "input_mode": "clipboard"},
        "advanced": {"retry_count": 4},
    }
    (tmp_path / "config.json").write_text(json.dumps(data), encoding="utf-8")
    manager = ConfigManager(tmp_path)
    config = manager.load()
    assert config.general.launch_minimized is True  # reset to default
    assert config.keyboard.input_mode == "clipboard"
    assert config.advanced.retry_count == 4
    assert any("General" in warning for warning in manager.last_warnings)


def test_invalid_hotkey_resets_hotkeys_not_the_whole_section(tmp_path: Path):
    data = {
        "keyboard": {
            "global_hotkey": "NONSENSE",
            "cancel_hotkey": "ALSO NONSENSE",
            "input_mode": "clipboard",
            "max_capture_chars": 5000,
        }
    }
    (tmp_path / "config.json").write_text(json.dumps(data), encoding="utf-8")
    config = ConfigManager(tmp_path).load()
    assert config.keyboard.global_hotkey == "CTRL+SHIFT+G"
    assert config.keyboard.cancel_hotkey == "CTRL+SHIFT+X"
    assert config.keyboard.input_mode == "clipboard"
    assert config.keyboard.max_capture_chars == 5000


def test_undecryptable_key_is_reported_not_crashed(tmp_path: Path):
    data = {"provider": {"base_url": "https://x.test/v1", "api_key_dpapi": "bm90LWEtYmxvYg=="}}
    (tmp_path / "config.json").write_text(json.dumps(data), encoding="utf-8")
    manager = ConfigManager(tmp_path)
    config = manager.load()
    assert config.provider.api_key == ""
    assert manager.key_error
    assert manager.last_warnings


def test_legacy_plaintext_key_is_migrated_on_next_save(tmp_path: Path):
    data = {"provider": {"base_url": "https://x.test/v1", "api_key": "legacy-plain-key"}}
    (tmp_path / "config.json").write_text(json.dumps(data), encoding="utf-8")
    manager = ConfigManager(tmp_path)
    config = manager.load()
    assert config.provider.api_key == "legacy-plain-key"
    manager.save(config)
    raw = (tmp_path / "config.json").read_text(encoding="utf-8")
    assert "legacy-plain-key" not in raw
    assert manager.load().provider.api_key == "legacy-plain-key"


def test_save_fails_when_dpapi_fails(tmp_path: Path, monkeypatch):
    manager = ConfigManager(tmp_path)
    manager.save(AppConfig())
    before = (tmp_path / "config.json").read_text(encoding="utf-8")

    import config.config_manager as module

    def boom(_text):
        raise module.DPAPIError("simulated")

    monkeypatch.setattr(module, "protect_text", boom)
    with pytest.raises(ConfigError):
        manager.save(
            AppConfig(
                provider=ProviderSettings(
                    base_url="https://custom.example.com/v1",
                    model="custom-model",
                    api_key="sk-will-not-save",
                )
            )
        )
    assert (tmp_path / "config.json").read_text(encoding="utf-8") == before
    assert "sk-will-not-save" not in before


def test_data_dir_env_override(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("GHOSTCODE_HOME", str(tmp_path / "custom"))
    manager = ConfigManager()
    assert manager.data_dir == tmp_path / "custom"
    manager.ensure_dirs()
    assert manager.log_dir.exists()


def test_no_temp_files_left_behind(tmp_path: Path):
    manager = ConfigManager(tmp_path)
    manager.save(AppConfig())
    leftovers = list(tmp_path.glob("*.tmp-*"))
    assert leftovers == []


def test_generation_bounds():
    from config.config_manager import GenerationSettings

    with pytest.raises(ValidationError):
        GenerationSettings(temperature=3.0)
    with pytest.raises(ValidationError):
        GenerationSettings(max_tokens=0)
    with pytest.raises(ValidationError):
        GenerationSettings(timeout_seconds=0)
    assert GenerationSettings(temperature=1.5).temperature == 1.5
