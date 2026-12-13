"""OpenAI-compatible chat completions provider.

Works with OpenAI, OpenRouter, Groq, DeepSeek, LM Studio, Ollama's
OpenAI-compatible endpoint and any other service that implements
``POST /chat/completions``.
"""

from __future__ import annotations

import json
from typing import Any

from config.config_manager import GenerationSettings, ProviderSettings
from providers.base import AIProviderError, BaseProvider, ErrorKind


class OpenAICompatibleProvider(BaseProvider):
    def __init__(
        self, settings: ProviderSettings, generation: GenerationSettings | None = None
    ) -> None:
        super().__init__(settings, generation)
        if not settings.base_url:
            raise AIProviderError(ErrorKind.CONFIG, "No API base URL configured. Open Settings → AI Provider.")
        if not settings.model:
            raise AIProviderError(ErrorKind.CONFIG, "No model configured. Open Settings → AI Provider.")

    @property
    def endpoint_url(self) -> str:
        base = self.settings.base_url.rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        return f"{base}/chat/completions"

    @property
    def headers(self) -> dict[str, str]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "GhostCodeAI/1.0",
        }
        # Custom headers first so the authentication header below always wins.
        for key, value in self.settings.headers.items():
            headers[key] = value
        if self.settings.api_key:
            headers["Authorization"] = f"Bearer {self.settings.api_key}"
        return headers

    def build_payload(self, system_prompt: str, user_text: str) -> dict[str, Any]:
        messages: list[dict[str, str]] = []
        if system_prompt.strip():
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_text})
        payload: dict[str, Any] = {
            "model": self.settings.model,
            "messages": messages,
            "temperature": self.generation.temperature,
            "max_tokens": self.generation.max_tokens,
            "stream": False,
        }
        return payload

    def parse_response(self, payload: dict[str, Any]) -> str:
        self.last_usage = None
        usage = payload.get("usage")
        if isinstance(usage, dict):
            total = usage.get("total_tokens")
            if isinstance(total, int) and not isinstance(total, bool):
                self.last_usage = total
        try:
            choices = payload["choices"]
        except (KeyError, TypeError) as exc:
            raise AIProviderError(
                ErrorKind.INVALID_RESPONSE, "The AI provider returned an unexpected response format."
            ) from exc
        if not isinstance(choices, list) or not choices:
            raise AIProviderError(ErrorKind.INVALID_RESPONSE, "The AI provider returned no choices.")
        choice = choices[0]
        if not isinstance(choice, dict):
            raise AIProviderError(ErrorKind.INVALID_RESPONSE, "The AI provider returned a malformed choice.")
        if choice.get("finish_reason") == "content_filter":
            raise AIProviderError(
                ErrorKind.REQUEST, "The provider blocked this request (content filter). Try rephrasing it."
            )
        message = choice.get("message") or {}
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            # Some gateways return content parts rather than a plain string.
            parts = []
            for part in content:
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    parts.append(part["text"])
                elif isinstance(part, str):
                    parts.append(part)
            content = "".join(parts)
        if isinstance(content, str) and content.strip():
            return content
        # A reasoning model may only have emitted reasoning; that is not code.
        raise AIProviderError(ErrorKind.INVALID_RESPONSE, "The AI provider returned an empty response.")

    def parse_error(self, body: str) -> str | None:
        if not body:
            return None
        try:
            data = json.loads(body)
        except (json.JSONDecodeError, TypeError):
            return body.strip()[:300] or None
        if not isinstance(data, dict):
            return None
        error = data.get("error")
        if isinstance(error, dict):
            message = error.get("message") or error.get("detail")
        elif isinstance(error, str):
            message = error
        else:
            message = data.get("message") or data.get("detail")
        if isinstance(message, str) and message.strip():
            return message.strip()[:300]
        return None
