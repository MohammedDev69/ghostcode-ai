"""Select the provider implementation for the configured base URL."""

from __future__ import annotations

from urllib.parse import urlsplit

from config.config_manager import GenerationSettings, ProviderSettings
from config.defaults import TOKEN_HARBOR_HOST
from providers.base import BaseProvider
from providers.openai_compatible import OpenAICompatibleProvider
from providers.tokenharbor import TokenHarborProvider


def is_tokenharbor(settings: ProviderSettings) -> bool:
    try:
        return (urlsplit(settings.base_url).hostname or "").lower() == TOKEN_HARBOR_HOST
    except ValueError:
        return False


def create_provider(
    settings: ProviderSettings, generation: GenerationSettings | None = None
) -> BaseProvider:
    if is_tokenharbor(settings):
        return TokenHarborProvider(settings, generation)
    return OpenAICompatibleProvider(settings, generation)
