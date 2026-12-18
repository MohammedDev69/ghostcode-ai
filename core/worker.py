"""Background AI request worker.

Network I/O runs on a QThread with its own asyncio loop so the tray and any
window stay responsive.  Cancellation is cooperative and checked between
attempts and while the HTTP request is in flight.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import dataclass

from PySide6.QtCore import QThread, Signal

from config.config_manager import GenerationSettings, ProviderSettings
from config.defaults import TOKEN_HARBOR_ENV_VAR, TOKEN_HARBOR_SECRET_NAME
from core.ai_client import AIClient
from core.privacy_manager import PrivacyManager
from core.secrets import resolve_tokenharbor_key
from providers.base import AIProviderError, ErrorKind
from providers.factory import create_provider, is_tokenharbor

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class AIRequest:
    provider: ProviderSettings
    generation: GenerationSettings
    retry_count: int
    user_text: str


class AIRequestWorker(QThread):
    succeeded = Signal(str, object)  # response text, total_tokens or None
    failed = Signal(str, str, bool)  # kind, message, retryable

    def __init__(self, request: AIRequest, parent=None, client: AIClient | None = None) -> None:
        super().__init__(parent)
        self.request = request
        self._cancel = threading.Event()
        self._client = client

    def cancel(self) -> None:
        self._cancel.set()

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def run(self) -> None:  # pragma: no cover - exercised through controller tests
        request = self.request
        settings = request.provider
        if is_tokenharbor(settings):
            resolved = resolve_tokenharbor_key()
            if not resolved.available:
                self.failed.emit(
                    ErrorKind.CONFIG.value,
                    f"Token Harbor API key not found. Set {TOKEN_HARBOR_ENV_VAR} or create "
                    f"%LOCALAPPDATA%\\GhostCodeAI\\{TOKEN_HARBOR_SECRET_NAME}.",
                    False,
                )
                return
            settings = settings.model_copy(update={"api_key": resolved.key})
        key = settings.api_key
        try:
            provider = create_provider(settings, request.generation)
            client = self._client or AIClient()
            text = asyncio.run(
                client.complete(
                    provider,
                    system_prompt=request.generation.system_prompt,
                    user_text=request.user_text,
                    timeout=request.generation.timeout_seconds,
                    retry_count=request.retry_count,
                    cancel=self._cancel,
                )
            )
        except AIProviderError as exc:
            self.failed.emit(exc.kind.value, PrivacyManager.redact(exc.message, key), exc.retryable)
        except Exception:
            log.exception("Unexpected failure while contacting the AI provider")
            self.failed.emit(
                ErrorKind.UNKNOWN.value,
                "An unexpected error occurred while contacting the AI provider.",
                False,
            )
        else:
            if not self._cancel.is_set():
                self.succeeded.emit(text, provider.last_usage)


class ModelListWorker(QThread):
    """Fetch /models without sending a chat request."""

    models_ready = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        provider: ProviderSettings,
        *,
        timeout: float = 30.0,
        client: AIClient | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.provider = provider
        self.timeout = timeout
        self._client = client

    def run(self) -> None:  # pragma: no cover - exercised through worker tests
        settings = self.provider
        key = settings.api_key
        try:
            if is_tokenharbor(settings):
                resolved = resolve_tokenharbor_key()
                if not resolved.available:
                    self.failed.emit(
                        f"Token Harbor API key not found. Set {TOKEN_HARBOR_ENV_VAR} or create "
                        f"%LOCALAPPDATA%\\GhostCodeAI\\{TOKEN_HARBOR_SECRET_NAME}."
                    )
                    return
                settings = settings.model_copy(update={"api_key": resolved.key})
                key = resolved.key
            provider = create_provider(settings)
            client = self._client or AIClient()
            models = asyncio.run(client.list_models(provider, timeout=self.timeout))
        except AIProviderError as exc:
            self.failed.emit(PrivacyManager.redact(exc.message, key))
        except Exception:
            log.exception("Could not list provider models")
            self.failed.emit("Could not retrieve the model list.")
        else:
            self.models_ready.emit(models)
