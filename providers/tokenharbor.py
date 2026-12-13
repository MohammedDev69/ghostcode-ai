"""Token Harbor provider with a hard free-model policy.

Token Harbor is OpenAI-compatible, but this integration deliberately refuses
to use any model other than ``deepseek-v4.1-flash:free``.  There is no paid
fallback: if the free model fails, the original error is reported to the user.
"""

from __future__ import annotations

from urllib.parse import urlsplit

from config.config_manager import GenerationSettings, ProviderSettings
from config.defaults import TOKEN_HARBOR_BASE_URL, TOKEN_HARBOR_HOST, TOKEN_HARBOR_MODEL
from providers.base import AIProviderError, ErrorKind
from providers.openai_compatible import OpenAICompatibleProvider


class TokenHarborProvider(OpenAICompatibleProvider):
    def __init__(
        self, settings: ProviderSettings, generation: GenerationSettings | None = None
    ) -> None:
        super().__init__(settings, generation)
        parsed = urlsplit(settings.base_url.rstrip("/"))
        if parsed.scheme != "https" or (parsed.hostname or "").lower() != TOKEN_HARBOR_HOST:
            raise AIProviderError(
                ErrorKind.CONFIG,
                f"Token Harbor requests must go to https://{TOKEN_HARBOR_HOST}/v1 only.",
            )
        base = settings.base_url.rstrip("/")
        allowed = (TOKEN_HARBOR_BASE_URL, f"{TOKEN_HARBOR_BASE_URL}/chat/completions")
        if base.rstrip("/") not in allowed:
            raise AIProviderError(
                ErrorKind.CONFIG,
                f"Token Harbor base URL must be {TOKEN_HARBOR_BASE_URL}.",
            )
        if settings.model != TOKEN_HARBOR_MODEL:
            raise AIProviderError(
                ErrorKind.CONFIG,
                f"Token Harbor only permits the free model '{TOKEN_HARBOR_MODEL}'. "
                "Paid fallback is disabled.",
            )

    @property
    def models_url(self) -> str:
        return f"{TOKEN_HARBOR_BASE_URL}/models"
