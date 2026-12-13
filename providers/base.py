"""Provider abstraction shared by every hosted or self-hosted endpoint."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Any

import httpx

from config.config_manager import GenerationSettings, ProviderSettings


class ErrorKind(str, Enum):
    CONFIG = "config"
    AUTH = "auth"
    RATE_LIMIT = "rate_limit"
    QUOTA = "quota"
    TIMEOUT = "timeout"
    NETWORK = "network"
    INVALID_RESPONSE = "invalid_response"
    REQUEST = "request"
    CANCELLED = "cancelled"
    UNKNOWN = "unknown"


class AIProviderError(Exception):
    def __init__(
        self,
        kind: ErrorKind,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = False,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.message = message
        self.status_code = status_code
        self.retryable = retryable
        self.retry_after = retry_after

    def __str__(self) -> str:
        return self.message


class BaseProvider(ABC):
    """Turns settings into an HTTP request and a response into text."""

    def __init__(
        self, settings: ProviderSettings, generation: GenerationSettings | None = None
    ) -> None:
        self.settings = settings
        self.generation = generation or GenerationSettings()
        self.last_usage: int | None = None

    @property
    @abstractmethod
    def endpoint_url(self) -> str: ...

    @property
    def models_url(self) -> str:
        base = self.settings.base_url.rstrip("/")
        if base.endswith("/chat/completions"):
            base = base[: -len("/chat/completions")]
        return f"{base}/models"

    @property
    @abstractmethod
    def headers(self) -> dict[str, str]: ...

    @abstractmethod
    def build_payload(self, system_prompt: str, user_text: str) -> dict[str, Any]: ...

    @abstractmethod
    def parse_response(self, payload: dict[str, Any]) -> str: ...

    @abstractmethod
    def parse_error(self, body: str) -> str | None: ...


def parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        seconds = float(value)
    except ValueError:
        try:
            from email.utils import parsedate_to_datetime
            from datetime import datetime, timezone

            moment = parsedate_to_datetime(value)
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=timezone.utc)
            seconds = (moment - datetime.now(timezone.utc)).total_seconds()
        except Exception:
            return None
    return max(0.0, min(seconds, 30.0))


def redact_secret(message: str, secret: str) -> str:
    if secret and len(secret) >= 4:
        message = message.replace(secret, "***")
    return message


def transport_error(exc: Exception) -> AIProviderError:
    if isinstance(exc, (httpx.ConnectTimeout, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout)):
        return AIProviderError(ErrorKind.TIMEOUT, "The AI provider did not respond in time.", retryable=True)
    if isinstance(exc, (httpx.ConnectError, httpx.NetworkError, httpx.RemoteProtocolError)):
        return AIProviderError(
            ErrorKind.NETWORK,
            "Could not reach the AI provider. Check the base URL and your connection.",
            retryable=True,
        )
    if isinstance(exc, httpx.TooManyRedirects):
        return AIProviderError(ErrorKind.REQUEST, "The AI provider returned too many redirects.")
    if isinstance(exc, httpx.HTTPError):
        return AIProviderError(ErrorKind.NETWORK, "Network request failed.", retryable=True)
    return AIProviderError(ErrorKind.UNKNOWN, "Unexpected error while contacting the AI provider.")
