"""Privacy policy decisions kept in one place."""

from __future__ import annotations

import re

from config.config_manager import AppConfig
from windows.native_api import IS_WINDOWS


class PrivacyManager:
    def __init__(self, config: AppConfig) -> None:
        self._config = config

    def update(self, config: AppConfig) -> None:
        self._config = config

    @property
    def password_detection_enabled(self) -> bool:
        return self._config.privacy.detect_password_fields

    @property
    def capture_indicator_enabled(self) -> bool:
        return self._config.privacy.show_capture_indicator

    @property
    def input_capture_disabled(self) -> bool:
        return self._config.privacy.disable_input_capture

    def effective_input_mode(self) -> str:
        if self._config.privacy.disable_input_capture or not IS_WINDOWS:
            return "clipboard"
        return self._config.keyboard.input_mode

    def keyboard_capture_allowed(self) -> tuple[bool, str]:
        if not IS_WINDOWS:
            return False, "Keyboard capture is only available on Windows."
        if self._config.privacy.disable_input_capture:
            return False, "Keyboard capture is disabled in Privacy settings. Clipboard input mode will be used."
        return True, ""

    @staticmethod
    def redact(text: str, api_key: str = "") -> str:
        if api_key and len(api_key) >= 4:
            text = text.replace(api_key, "***")
        text = re.sub(r"\bsk-[A-Za-z0-9_\-]{8,}\b", "***", text)
        text = re.sub(r"\bthk_(?:live|test)_[A-Za-z0-9_\-]{8,}\b", "***", text, flags=re.IGNORECASE)
        return text[:500]
