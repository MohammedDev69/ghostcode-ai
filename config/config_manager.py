"""Validated configuration models and encrypted persistence."""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from config.defaults import (
    APP_DATA_ENV,
    APP_DIR_NAME,
    CONFIG_SCHEMA_VERSION,
    DEFAULT_CANCEL_HOTKEY,
    DEFAULT_HOTKEY,
    DEFAULT_PROVIDER_NAME,
    DEFAULT_SYSTEM_PROMPT,
    EXTRACTION_STRATEGIES,
    INPUT_MODES,
    LOG_LEVELS,
    TOKEN_HARBOR_BASE_URL,
    TOKEN_HARBOR_HOST,
    TOKEN_HARBOR_MODEL,
)
from core.hotkey_spec import HotkeyFormatError, normalize_hotkey
from windows.dpapi import DPAPIError, protect_text, unprotect_text

log = logging.getLogger(__name__)


class ConfigError(RuntimeError):
    """Configuration is invalid or could not be persisted."""


def _clean(text: str, limit: int) -> str:
    text = text.strip()
    if len(text) > limit:
        raise ValueError(f"Value is too long (maximum {limit} characters)")
    return text


class _Section(BaseModel):
    model_config = ConfigDict(extra="ignore", validate_assignment=False)


class GeneralSettings(_Section):
    start_with_windows: bool = False
    launch_minimized: bool = True
    show_window_during_processing: bool = False
    enable_notifications: bool = True
    # Self-rendered cards work even when Windows toasts are suppressed or the
    # app's AUMID is not registered. Users can opt into native toasts.
    use_system_notifications: bool = False
    notification_duration_seconds: int = Field(default=6, ge=2, le=20)
    notification_sound: bool = False
    confirm_clipboard_input: bool = True
    minimize_to_tray: bool = True
    close_to_tray: bool = True


class ProviderSettings(_Section):
    provider_name: str = DEFAULT_PROVIDER_NAME
    base_url: str = TOKEN_HARBOR_BASE_URL
    # Never serialized: ConfigManager stores DPAPI ciphertext instead.
    api_key: str = Field(default="", exclude=True, repr=False)
    model: str = TOKEN_HARBOR_MODEL
    headers: dict[str, str] = Field(default_factory=dict)

    @field_validator("provider_name")
    @classmethod
    def _v_provider(cls, value: str) -> str:
        return _clean(value, 100) or "OpenAI-compatible"

    @field_validator("base_url")
    @classmethod
    def _v_url(cls, value: str) -> str:
        value = _clean(value, 500)
        if not value:
            return ""
        from urllib.parse import urlsplit

        parsed = urlsplit(value)
        if parsed.scheme not in ("http", "https"):
            raise ValueError("Base URL must start with http:// or https://")
        if not parsed.netloc:
            raise ValueError("Base URL is missing a host")
        if parsed.username or parsed.password:
            raise ValueError("Base URL must not contain credentials; use the API key field")
        if (parsed.hostname or "").lower() == TOKEN_HARBOR_HOST and parsed.scheme != "https":
            raise ValueError("Token Harbor requires HTTPS")
        return value.rstrip("/")

    @field_validator("api_key")
    @classmethod
    def _v_key(cls, value: str) -> str:
        value = value.strip()
        if any(ch in value for ch in "\r\n\x00"):
            raise ValueError("API key contains invalid characters")
        if len(value) > 8192:
            raise ValueError("API key is implausibly long")
        return value

    @field_validator("model")
    @classmethod
    def _v_model(cls, value: str) -> str:
        if any(ch in value for ch in "\r\n\x00"):
            raise ValueError("Model name contains invalid characters")
        return _clean(value, 200)

    @field_validator("headers")
    @classmethod
    def _v_headers(cls, value: dict[str, str]) -> dict[str, str]:
        if len(value) > 30:
            raise ValueError("Too many custom headers (maximum 30)")
        cleaned: dict[str, str] = {}
        for key, item in value.items():
            key = str(key).strip()
            item = str(item).strip()
            if not key or any(ch in key + item for ch in "\r\n\x00"):
                raise ValueError(f"Invalid header: {key or '<empty>'}")
            if any(ch in key for ch in " :"):
                raise ValueError(f"Header name must not contain spaces or colons: {key}")
            if len(key) > 100 or len(item) > 4096:
                raise ValueError(f"Header is too long: {key}")
            cleaned[key] = item
        return cleaned

    @model_validator(mode="after")
    def _tokenharbor_free_model_only(self) -> "ProviderSettings":
        if self.base_url:
            from urllib.parse import urlsplit

            if (urlsplit(self.base_url).hostname or "").lower() == TOKEN_HARBOR_HOST:
                if self.model != TOKEN_HARBOR_MODEL:
                    raise ValueError(
                        f"Token Harbor only permits the free model '{TOKEN_HARBOR_MODEL}'. "
                        "Paid fallback is disabled."
                    )
        return self


class GenerationSettings(_Section):
    system_prompt: str = DEFAULT_SYSTEM_PROMPT
    temperature: float = Field(default=0.7, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=1, le=200_000)
    timeout_seconds: float = Field(default=60.0, ge=1.0, le=600.0)
    extraction_strategy: str = "auto"

    @field_validator("system_prompt")
    @classmethod
    def _v_prompt(cls, value: str) -> str:
        value = value.replace("\x00", "")
        if len(value) > 20_000:
            raise ValueError("System prompt is too long (maximum 20000 characters)")
        return value

    @field_validator("extraction_strategy")
    @classmethod
    def _v_strategy(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in EXTRACTION_STRATEGIES:
            raise ValueError(f"Extraction strategy must be one of {EXTRACTION_STRATEGIES}")
        return value


class KeyboardSettings(_Section):
    global_hotkey: str = DEFAULT_HOTKEY
    cancel_hotkey: str = DEFAULT_CANCEL_HOTKEY
    input_mode: str = "keyboard"
    max_capture_chars: int = Field(default=20_000, ge=100, le=1_000_000)

    @field_validator("global_hotkey", "cancel_hotkey")
    @classmethod
    def _v_hotkey(cls, value: str) -> str:
        try:
            return normalize_hotkey(value)
        except HotkeyFormatError as exc:
            raise ValueError(str(exc)) from exc

    @field_validator("input_mode")
    @classmethod
    def _v_mode(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in INPUT_MODES:
            raise ValueError(f"Input mode must be one of {INPUT_MODES}")
        return value


class PrivacySettings(_Section):
    show_capture_indicator: bool = True
    detect_password_fields: bool = True
    disable_input_capture: bool = False


class AdvancedSettings(_Section):
    log_level: str = "INFO"
    retry_count: int = Field(default=2, ge=0, le=5)
    debug_mode: bool = False

    @field_validator("log_level")
    @classmethod
    def _v_level(cls, value: str) -> str:
        value = value.strip().upper()
        if value not in LOG_LEVELS:
            raise ValueError(f"Log level must be one of {LOG_LEVELS}")
        return value


class AppConfig(_Section):
    schema_version: int = CONFIG_SCHEMA_VERSION
    general: GeneralSettings = Field(default_factory=GeneralSettings)
    provider: ProviderSettings = Field(default_factory=ProviderSettings)
    generation: GenerationSettings = Field(default_factory=GenerationSettings)
    keyboard: KeyboardSettings = Field(default_factory=KeyboardSettings)
    privacy: PrivacySettings = Field(default_factory=PrivacySettings)
    advanced: AdvancedSettings = Field(default_factory=AdvancedSettings)

    @model_validator(mode="after")
    def _unique_hotkeys(self) -> "AppConfig":
        if self.keyboard.global_hotkey == self.keyboard.cancel_hotkey:
            # Both would fight over one registration; keep the cancel key safe.
            candidate = (
                DEFAULT_CANCEL_HOTKEY
                if self.keyboard.global_hotkey != DEFAULT_CANCEL_HOTKEY
                else DEFAULT_HOTKEY
            )
            if candidate == self.keyboard.global_hotkey:
                candidate = "CTRL+ALT+SHIFT+F12"
            self.keyboard.cancel_hotkey = candidate
        return self

    def effective_input_mode(self) -> str:
        """Privacy settings win over the requested input mode."""
        if self.privacy.disable_input_capture:
            return "clipboard"
        return self.keyboard.input_mode


def default_config() -> AppConfig:
    return AppConfig()


class ConfigManager:
    """Loads/saves ``config.json`` with the API key protected by DPAPI."""

    def __init__(self, data_dir: Path | str | None = None) -> None:
        self._data_dir = Path(data_dir) if data_dir else self.default_data_dir()
        self.last_warnings: list[str] = []
        self.key_error: str | None = None

    @staticmethod
    def default_data_dir() -> Path:
        override = os.environ.get(APP_DATA_ENV)
        if override:
            return Path(override).expanduser()
        local = os.environ.get("LOCALAPPDATA")
        if local:
            return Path(local) / APP_DIR_NAME
        return Path.home() / f".{APP_DIR_NAME.lower()}"

    @property
    def data_dir(self) -> Path:
        return self._data_dir

    @property
    def config_path(self) -> Path:
        return self._data_dir / "config.json"

    @property
    def log_dir(self) -> Path:
        return self._data_dir / "logs"

    def ensure_dirs(self) -> None:
        self._data_dir.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ load
    def load(self) -> AppConfig:
        self.last_warnings = []
        self.key_error = None
        path = self.config_path
        if not path.exists():
            return default_config()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            self._quarantine(path)
            self.last_warnings.append(f"Configuration file was unreadable and has been reset ({exc}).")
            return default_config()
        if not isinstance(raw, dict):
            self._quarantine(path)
            self.last_warnings.append("Configuration file did not contain an object; it has been reset.")
            return default_config()

        warnings = self.last_warnings
        config = AppConfig(
            general=self._section(GeneralSettings, raw.get("general"), "General", warnings),
            provider=self._provider(raw.get("provider"), warnings),
            generation=self._section(GenerationSettings, raw.get("generation"), "Generation", warnings),
            keyboard=self._keyboard(raw.get("keyboard"), warnings),
            privacy=self._section(PrivacySettings, raw.get("privacy"), "Privacy", warnings),
            advanced=self._section(AdvancedSettings, raw.get("advanced"), "Advanced", warnings),
        )
        log.info("Configuration loaded from %s", path)
        return config

    def _keyboard(self, raw: Any, warnings: list[str]) -> KeyboardSettings:
        if not isinstance(raw, dict):
            return KeyboardSettings()
        try:
            return KeyboardSettings.model_validate(raw)
        except ValidationError as exc:
            warnings.append(f"Some keyboard settings were invalid and reset: {_summarize(exc)}")
            raw = dict(raw)
            raw["global_hotkey"] = DEFAULT_HOTKEY
            raw["cancel_hotkey"] = DEFAULT_CANCEL_HOTKEY
            try:
                return KeyboardSettings.model_validate(raw)
            except ValidationError:
                return KeyboardSettings()

    def _provider(self, raw: Any, warnings: list[str]) -> ProviderSettings:
        if not isinstance(raw, dict):
            raw = {}
        data = dict(raw)
        encrypted = data.pop("api_key_dpapi", "")
        legacy_plain = data.pop("api_key", "")
        if legacy_plain:
            warnings.append("A plaintext API key was found; re-save settings to migrate it.")
        try:
            provider = ProviderSettings.model_validate(data)
        except ValidationError as exc:
            warnings.append(f"Provider settings were invalid and reset: {_summarize(exc)}")
            provider = ProviderSettings()

        from urllib.parse import urlsplit

        is_tokenharbor = (
            (urlsplit(provider.base_url).hostname or "").lower() == TOKEN_HARBOR_HOST
        )
        if is_tokenharbor:
            if encrypted or legacy_plain:
                provider.api_key = ""
                warnings.append(
                    "Token Harbor keys are never stored in config.json. "
                    "Set TOKEN_HARBOR_API_KEY or use the local tokenharbor.key file."
                )
            return provider

        if encrypted:
            try:
                provider.api_key = unprotect_text(str(encrypted))
            except (DPAPIError, UnicodeDecodeError) as exc:
                self.key_error = f"Saved API key could not be decrypted ({exc}). Enter it again."
                warnings.append(self.key_error)
        elif legacy_plain:
            provider.api_key = str(legacy_plain)
        return provider

    @staticmethod
    def _section(model: type[_Section], raw: Any, label: str, warnings: list[str]) -> Any:
        if not isinstance(raw, dict):
            return model()
        try:
            return model.model_validate(raw)
        except ValidationError as exc:
            warnings.append(f"{label} settings were invalid and reset: {_summarize(exc)}")
            return model()

    def _quarantine(self, path: Path) -> None:
        try:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            target = path.with_suffix(f".corrupt-{stamp}.json")
            os.replace(path, target)
            log.warning("Moved unreadable configuration to %s", target)
        except OSError:
            log.exception("Could not quarantine unreadable configuration")

    # ------------------------------------------------------------------ save
    def save(self, config: AppConfig) -> None:
        self.ensure_dirs()
        payload = config.model_dump(mode="json")
        provider_payload = dict(payload.get("provider", {}))
        provider_payload.pop("api_key", None)
        api_key = config.provider.api_key.strip()
        from urllib.parse import urlsplit

        if (urlsplit(config.provider.base_url).hostname or "").lower() == TOKEN_HARBOR_HOST:
            # Token Harbor keys come from the environment or a local secret
            # file and must never be written into configuration.
            api_key = ""
        if api_key:
            try:
                provider_payload["api_key_dpapi"] = protect_text(api_key)
            except DPAPIError as exc:
                raise ConfigError(f"Could not encrypt the API key: {exc}") from exc
        else:
            provider_payload["api_key_dpapi"] = ""
        payload["provider"] = provider_payload
        payload["schema_version"] = CONFIG_SCHEMA_VERSION

        serialized = json.dumps(payload, indent=2, ensure_ascii=False)
        if api_key and api_key in serialized:
            # Defensive: never allow a key to reach disk in plaintext.
            raise ConfigError("Refusing to write configuration: API key would be stored in plaintext")
        self._atomic_write(self.config_path, serialized)
        log.info("Configuration saved to %s", self.config_path)

    @staticmethod
    def _atomic_write(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + f".tmp-{os.getpid()}")
        try:
            with open(temp, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temp, path)
        finally:
            try:
                if temp.exists():
                    temp.unlink()
            except OSError:
                pass


def _summarize(exc: ValidationError) -> str:
    parts = []
    for error in exc.errors()[:3]:
        location = ".".join(str(part) for part in error.get("loc", ()))
        parts.append(f"{location}: {error.get('msg', 'invalid value')}")
    return "; ".join(parts) or "invalid value"
