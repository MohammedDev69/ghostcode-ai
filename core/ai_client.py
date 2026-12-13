"""Asynchronous AI client with bounded retries and cancellation."""

from __future__ import annotations

import asyncio
import json
import logging
import random
import threading
from typing import Awaitable, Callable

import httpx

from providers.base import (
    AIProviderError,
    BaseProvider,
    ErrorKind,
    parse_retry_after,
    redact_secret,
    transport_error,
)

log = logging.getLogger(__name__)

SleepFunction = Callable[[float], Awaitable[None]]


class AIClient:
    def __init__(
        self,
        transport: httpx.AsyncBaseTransport | None = None,
        *,
        sleep: SleepFunction = asyncio.sleep,
        backoff_base: float = 0.6,
        backoff_cap: float = 8.0,
    ) -> None:
        self._transport = transport
        self._sleep = sleep
        self._backoff_base = backoff_base
        self._backoff_cap = backoff_cap

    async def complete(
        self,
        provider: BaseProvider,
        *,
        system_prompt: str,
        user_text: str,
        timeout: float,
        retry_count: int,
        cancel: threading.Event | None = None,
    ) -> str:
        if not user_text.strip():
            raise AIProviderError(ErrorKind.CONFIG, "There is no input text to send.")
        attempts = max(0, retry_count) + 1
        payload = provider.build_payload(system_prompt, user_text)
        timeout_config = httpx.Timeout(timeout, connect=min(10.0, timeout))
        headers = provider.headers
        last_error: AIProviderError | None = None

        async with httpx.AsyncClient(
            timeout=timeout_config,
            transport=self._transport,
            follow_redirects=False,
        ) as client:
            for attempt in range(attempts):
                if cancel is not None and cancel.is_set():
                    raise AIProviderError(ErrorKind.CANCELLED, "Request cancelled.")
                try:
                    response = await self._post(
                        client, provider.endpoint_url, headers, payload, cancel
                    )
                except AIProviderError:
                    raise
                except Exception as exc:  # httpx transport layer
                    error = transport_error(exc)
                    last_error = error
                    if not error.retryable or attempt == attempts - 1:
                        raise error from exc
                else:
                    if 200 <= response.status_code < 300:
                        return self._decode(provider, response)
                    error = self._status_error(provider, response)
                    if not error.retryable or attempt == attempts - 1:
                        raise error
                    last_error = error

                delay = self._delay(attempt, last_error)
                log.info(
                    "AI request attempt %s/%s failed (%s); retrying in %.1fs",
                    attempt + 1,
                    attempts,
                    last_error.kind.value if last_error else "unknown",
                    delay,
                )
                await self._sleep_cancellable(delay, cancel)

        raise last_error or AIProviderError(ErrorKind.UNKNOWN, "The AI request failed.")

    async def _post(
        self,
        client: httpx.AsyncClient,
        url: str,
        headers: dict[str, str],
        payload: dict,
        cancel: threading.Event | None,
    ) -> httpx.Response:
        if cancel is None:
            return await client.post(url, headers=headers, json=payload)
        request_task = asyncio.ensure_future(client.post(url, headers=headers, json=payload))
        while True:
            done, _ = await asyncio.wait({request_task}, timeout=0.1)
            if done:
                return request_task.result()
            if cancel.is_set():
                request_task.cancel()
                await asyncio.gather(request_task, return_exceptions=True)
                raise AIProviderError(ErrorKind.CANCELLED, "Request cancelled.")

    def _decode(self, provider: BaseProvider, response: httpx.Response) -> str:
        try:
            data = response.json()
        except (json.JSONDecodeError, ValueError):
            raise AIProviderError(
                ErrorKind.INVALID_RESPONSE, "The AI provider returned a response that is not valid JSON."
            ) from None
        if not isinstance(data, dict):
            raise AIProviderError(ErrorKind.INVALID_RESPONSE, "The AI provider returned an unexpected payload.")
        return provider.parse_response(data)

    async def list_models(
        self,
        provider: BaseProvider,
        *,
        timeout: float = 30.0,
        cancel: threading.Event | None = None,
    ) -> list[str]:
        """GET /models; used to confirm the free Token Harbor model exists."""
        if cancel is not None and cancel.is_set():
            raise AIProviderError(ErrorKind.CANCELLED, "Request cancelled.")
        timeout_config = httpx.Timeout(timeout, connect=min(10.0, timeout))
        async with httpx.AsyncClient(
            timeout=timeout_config,
            transport=self._transport,
            follow_redirects=False,
        ) as client:
            response = await client.get(provider.models_url, headers=provider.headers)
        if not 200 <= response.status_code < 300:
            raise self._status_error(provider, response)
        if cancel is not None and cancel.is_set():
            raise AIProviderError(ErrorKind.CANCELLED, "Request cancelled.")
        try:
            data = response.json()
        except (json.JSONDecodeError, ValueError):
            raise AIProviderError(
                ErrorKind.INVALID_RESPONSE, "The model list response is not valid JSON."
            ) from None
        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise AIProviderError(
                ErrorKind.INVALID_RESPONSE, "The model list response has an unexpected format."
            )
        models: list[str] = []
        for item in items:
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                models.append(item["id"])
            elif isinstance(item, str):
                models.append(item)
        if not models:
            raise AIProviderError(ErrorKind.INVALID_RESPONSE, "The provider returned no models.")
        return models

    def _status_error(self, provider: BaseProvider, response: httpx.Response) -> AIProviderError:
        status = response.status_code
        try:
            body = response.text
        except Exception:
            body = ""
        detail = provider.parse_error(body) or ""
        detail = redact_secret(detail, provider.settings.api_key)
        suffix = f" {detail}" if detail else ""
        if status in (401, 403):
            return AIProviderError(
                ErrorKind.AUTH,
                f"Authentication failed ({status}). The API key is invalid, revoked, or missing.{suffix}",
                status_code=status,
            )
        if status == 402:
            return AIProviderError(
                ErrorKind.QUOTA,
                "Free quota exhausted or unavailable (402). No automatic retry was attempted."
                f" Check your Token Harbor quota and try again later.{suffix}",
                status_code=status,
            )
        if status == 429:
            retry_after = parse_retry_after(response.headers.get("Retry-After"))
            hint = f" Try again in about {int(retry_after)} seconds." if retry_after else ""
            return AIProviderError(
                ErrorKind.RATE_LIMIT,
                f"Rate limit or free quota reached (429). No automatic retry was attempted.{hint}{suffix}",
                status_code=status,
                retryable=False,
                retry_after=retry_after,
            )
        if status in (408, 425):
            return AIProviderError(
                ErrorKind.TIMEOUT,
                f"The provider timed out ({status}).{suffix}",
                status_code=status,
                retryable=True,
            )
        if status >= 500:
            return AIProviderError(
                ErrorKind.NETWORK,
                f"The provider failed with a server error ({status}).{suffix}",
                status_code=status,
                retryable=True,
            )
        return AIProviderError(
            ErrorKind.REQUEST,
            f"The provider rejected the request ({status}).{suffix}",
            status_code=status,
        )

    def _delay(self, attempt: int, error: AIProviderError | None) -> float:
        if error is not None and error.retry_after is not None:
            return max(0.0, error.retry_after)
        delay = min(self._backoff_cap, self._backoff_base * (2**attempt))
        return delay + random.uniform(0, delay * 0.25)

    async def _sleep_cancellable(self, delay: float, cancel: threading.Event | None) -> None:
        if delay <= 0:
            return
        if cancel is None:
            await self._sleep(delay)
            return
        waited = 0.0
        step = 0.1
        while waited < delay:
            if cancel.is_set():
                raise AIProviderError(ErrorKind.CANCELLED, "Request cancelled.")
            await self._sleep(min(step, delay - waited))
            waited += step
