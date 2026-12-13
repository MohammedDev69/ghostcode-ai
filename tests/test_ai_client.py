from __future__ import annotations

import asyncio
import json
import threading

import httpx
import pytest

from config.config_manager import GenerationSettings, ProviderSettings
from core.ai_client import AIClient
from providers.base import AIProviderError, ErrorKind, parse_retry_after
from providers.openai_compatible import OpenAICompatibleProvider


def make_provider(**overrides) -> OpenAICompatibleProvider:
    data = {
        "base_url": "https://api.example.com/v1",
        "api_key": "sk-test-key-1234567890",
        "model": "test-model",
    }
    data.update(overrides)
    generation = GenerationSettings(temperature=0.3, max_tokens=1234)
    return OpenAICompatibleProvider(ProviderSettings(**data), generation)


def client_with(handler, **kwargs) -> tuple[AIClient, list[float]]:
    delays: list[float] = []

    async def sleep(delay: float) -> None:
        delays.append(delay)

    transport = httpx.MockTransport(handler)
    return AIClient(transport=transport, sleep=sleep, **kwargs), delays


def completion(text: str = "print('ok')") -> dict:
    return {
        "id": "chatcmpl-test",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
    }


def run(client: AIClient, **kwargs):
    provider = kwargs.pop("provider", None) or make_provider()
    return asyncio.run(
        client.complete(
            provider,
            system_prompt="CODE ONLY",
            user_text="write a function",
            timeout=10,
            retry_count=kwargs.pop("retry_count", 2),
            **kwargs,
        )
    )


def test_successful_request_shape():
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, json=completion("def f():\n    return 1"))

    client, delays = client_with(handler)
    text = run(client, retry_count=0)
    assert text == "def f():\n    return 1"
    assert delays == []
    request = captured[0]
    assert str(request.url) == "https://api.example.com/v1/chat/completions"
    assert request.headers["Authorization"] == "Bearer sk-test-key-1234567890"
    assert request.headers["Content-Type"] == "application/json"
    payload = json.loads(request.content)
    assert payload["model"] == "test-model"
    assert payload["stream"] is False
    assert payload["temperature"] == 0.3
    assert payload["max_tokens"] == 1234
    assert payload["messages"][0] == {"role": "system", "content": "CODE ONLY"}
    assert payload["messages"][1] == {"role": "user", "content": "write a function"}


def test_base_url_already_containing_endpoint():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json=completion())

    provider = make_provider(base_url="https://api.example.com/v1/chat/completions")
    client, _ = client_with(handler)
    run(client, provider=provider, retry_count=0)
    assert seen == ["https://api.example.com/v1/chat/completions"]


def test_custom_headers_and_auth_precedence():
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(200, json=completion())

    provider = make_provider(
        headers={"HTTP-Referer": "https://example.com", "Authorization": "Bearer wrong"}
    )
    client, _ = client_with(handler)
    run(client, provider=provider, retry_count=0)
    assert captured[0].headers["HTTP-Referer"] == "https://example.com"
    assert captured[0].headers["Authorization"] == "Bearer sk-test-key-1234567890"


def test_no_api_key_means_no_authorization_header():
    captured = []

    def handler(request):
        captured.append(request)
        return httpx.Response(200, json=completion())

    provider = make_provider(api_key="")
    client, _ = client_with(handler)
    run(client, provider=provider, retry_count=0)
    assert "Authorization" not in captured[0].headers


def test_authentication_failure_is_not_retried():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(401, json={"error": {"message": "Invalid key"}})

    client, _ = client_with(handler)
    with pytest.raises(AIProviderError) as info:
        run(client, retry_count=3)
    assert info.value.kind is ErrorKind.AUTH
    assert info.value.status_code == 401
    assert info.value.retryable is False
    assert len(calls) == 1


def test_rate_limit_is_not_retried():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(429, headers={"Retry-After": "5"}, json={"error": "slow down"})

    client, delays = client_with(handler)
    with pytest.raises(AIProviderError) as info:
        run(client, retry_count=3)
    assert info.value.kind is ErrorKind.RATE_LIMIT
    assert info.value.retryable is False
    assert calls == 1
    assert delays == []
    assert "no automatic retry" in info.value.message.lower()


def test_free_quota_exhausted_is_not_retried():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(402, json={"error": {"message": "free quota exhausted"}})

    client, delays = client_with(handler)
    with pytest.raises(AIProviderError) as info:
        run(client, retry_count=3)
    assert info.value.kind is ErrorKind.QUOTA
    assert info.value.retryable is False
    assert calls == 1
    assert delays == []
    assert "402" in info.value.message
    assert "no automatic retry" in info.value.message.lower()


def test_server_error_retries_with_backoff_then_succeeds():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        if calls < 3:
            return httpx.Response(500, text="upstream exploded")
        return httpx.Response(200, json=completion())

    client, delays = client_with(handler, backoff_base=0.5)
    assert run(client, retry_count=2) == "print('ok')"
    assert calls == 3
    assert len(delays) == 2
    assert 0.4 <= delays[0] <= 0.7
    assert 0.8 <= delays[1] <= 1.4


def test_retries_exhausted_raise_network_error():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(503, text="down")

    client, delays = client_with(handler)
    with pytest.raises(AIProviderError) as info:
        run(client, retry_count=2)
    assert info.value.kind is ErrorKind.NETWORK
    assert calls == 3
    assert len(delays) == 2


def test_bad_request_is_not_retried():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(400, json={"error": {"message": "bad model"}})

    client, _ = client_with(handler)
    with pytest.raises(AIProviderError) as info:
        run(client, retry_count=3)
    assert info.value.kind is ErrorKind.REQUEST
    assert "bad model" in info.value.message
    assert calls == 1


def test_timeout_retries_then_fails():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        raise httpx.ReadTimeout("timed out", request=request)

    client, _ = client_with(handler)
    with pytest.raises(AIProviderError) as info:
        run(client, retry_count=1)
    assert info.value.kind is ErrorKind.TIMEOUT
    assert calls == 2


def test_connection_error_is_retried():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        raise httpx.ConnectError("no route", request=request)

    client, _ = client_with(handler)
    with pytest.raises(AIProviderError) as info:
        run(client, retry_count=1)
    assert info.value.kind is ErrorKind.NETWORK
    assert calls == 2


def test_invalid_json_is_reported():
    def handler(request):
        return httpx.Response(200, content=b"this is not json")

    client, _ = client_with(handler)
    with pytest.raises(AIProviderError) as info:
        run(client, retry_count=0)
    assert info.value.kind is ErrorKind.INVALID_RESPONSE


def test_empty_content_is_reported():
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": "   "}}]})

    client, _ = client_with(handler)
    with pytest.raises(AIProviderError) as info:
        run(client, retry_count=0)
    assert info.value.kind is ErrorKind.INVALID_RESPONSE


def test_malformed_payload_is_reported():
    def handler(request):
        return httpx.Response(200, json={"unexpected": True})

    client, _ = client_with(handler)
    with pytest.raises(AIProviderError) as info:
        run(client, retry_count=0)
    assert info.value.kind is ErrorKind.INVALID_RESPONSE


def test_content_parts_are_joined():
    def handler(request):
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": [
                                {"type": "text", "text": "line one\n"},
                                {"type": "text", "text": "line two"},
                            ]
                        }
                    }
                ],
                "usage": {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7},
            },
        )

    client, _ = client_with(handler)
    provider = make_provider()
    assert run(client, provider=provider, retry_count=0) == "line one\nline two"
    assert provider.last_usage == 7


def test_list_models_reads_data_ids_and_sends_auth():
    captured = []

    def handler(request):
        captured.append(request)
        assert request.method == "GET"
        return httpx.Response(
            200,
            json={"data": [{"id": "deepseek-v4.1-flash:free"}, {"id": "other-model"}]},
        )

    client, _ = client_with(handler)
    provider = make_provider()
    models = asyncio.run(client.list_models(provider, timeout=5))
    assert models == ["deepseek-v4.1-flash:free", "other-model"]
    assert str(captured[0].url) == "https://api.example.com/v1/models"
    assert captured[0].headers["Authorization"] == "Bearer sk-test-key-1234567890"


def test_list_models_auth_error_is_clear():
    def handler(request):
        return httpx.Response(401, json={"error": {"message": "revoked"}})

    client, _ = client_with(handler)
    with pytest.raises(AIProviderError) as info:
        asyncio.run(client.list_models(make_provider(), timeout=5))
    assert info.value.kind is ErrorKind.AUTH
    assert "revoked" in info.value.message


def test_list_models_rejects_bad_payload():
    def handler(request):
        return httpx.Response(200, json={"unexpected": True})

    client, _ = client_with(handler)
    with pytest.raises(AIProviderError) as info:
        asyncio.run(client.list_models(make_provider(), timeout=5))
    assert info.value.kind is ErrorKind.INVALID_RESPONSE


def test_content_filter_is_reported():
    def handler(request):
        return httpx.Response(
            200, json={"choices": [{"finish_reason": "content_filter", "message": {"content": ""}}]}
        )

    client, _ = client_with(handler)
    with pytest.raises(AIProviderError) as info:
        run(client, retry_count=0)
    assert info.value.kind is ErrorKind.REQUEST


def test_cancellation_before_request():
    called = threading.Event()

    def handler(request):
        called.set()
        return httpx.Response(200, json=completion())

    cancel = threading.Event()
    cancel.set()
    client, _ = client_with(handler)
    with pytest.raises(AIProviderError) as info:
        run(client, retry_count=0, cancel=cancel)
    assert info.value.kind is ErrorKind.CANCELLED
    assert not called.is_set()


def test_empty_input_is_a_config_error():
    def handler(request):
        raise AssertionError("must not be called")

    client, _ = client_with(handler)
    provider = make_provider()
    with pytest.raises(AIProviderError) as info:
        asyncio.run(
            client.complete(
                provider,
                system_prompt="x",
                user_text="   ",
                timeout=10,
                retry_count=0,
            )
        )
    assert info.value.kind is ErrorKind.CONFIG


def test_provider_requires_url_and_model():
    with pytest.raises(AIProviderError):
        OpenAICompatibleProvider(ProviderSettings(base_url="", model="m"))
    with pytest.raises(AIProviderError):
        OpenAICompatibleProvider(ProviderSettings(base_url="https://x/v1", model=""))


def test_secret_is_redacted_from_provider_error():
    def handler(request):
        return httpx.Response(
            500,
            json={"error": {"message": "key sk-test-key-1234567890 rejected"}},
        )

    client, _ = client_with(handler)
    with pytest.raises(AIProviderError) as info:
        run(client, retry_count=0)
    assert "sk-test-key-1234567890" not in info.value.message
    assert "***" in info.value.message


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        ("2", 2.0),
        ("0", 0.0),
        ("120", 30.0),
        ("not-a-number", None),
    ],
)
def test_parse_retry_after(value, expected):
    assert parse_retry_after(value) == expected


def test_parse_retry_after_http_date():
    assert parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0.0
