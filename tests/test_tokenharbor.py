from __future__ import annotations

import time

import httpx
import pytest
from pydantic import ValidationError

from config.config_manager import (
    AppConfig,
    ConfigManager,
    GenerationSettings,
    ProviderSettings,
)
from config.defaults import TOKEN_HARBOR_BASE_URL, TOKEN_HARBOR_MODEL
from core.ai_client import AIClient
from core.secrets import resolve_tokenharbor_key
from core.worker import AIRequest, AIRequestWorker
from providers.base import AIProviderError, ErrorKind
from providers.factory import create_provider, is_tokenharbor
from providers.tokenharbor import TokenHarborProvider


def _settings(**overrides) -> ProviderSettings:
    data = {"base_url": TOKEN_HARBOR_BASE_URL, "model": TOKEN_HARBOR_MODEL}
    data.update(overrides)
    return ProviderSettings(**data)


def _generation() -> GenerationSettings:
    return GenerationSettings(
        system_prompt="You are a helpful assistant.",
        temperature=0.7,
        max_tokens=64,
        timeout_seconds=10,
        extraction_strategy="auto",
    )


def test_tokenharbor_provider_request_shape():
    provider = TokenHarborProvider(_settings(), _generation())
    assert provider.endpoint_url == "https://tokenharbor.ai/v1/chat/completions"
    assert provider.models_url == "https://tokenharbor.ai/v1/models"
    payload = provider.build_payload("You are a helpful assistant.", "Hello")
    assert payload["model"] == TOKEN_HARBOR_MODEL
    assert payload["messages"][0] == {"role": "system", "content": "You are a helpful assistant."}
    assert payload["messages"][1] == {"role": "user", "content": "Hello"}
    assert payload["max_tokens"] == 64
    assert payload["temperature"] == 0.7
    assert payload["stream"] is False


def test_tokenharbor_rejects_wrong_model_without_fallback():
    settings = _settings()
    settings.model = "some-paid-model"
    with pytest.raises(AIProviderError) as info:
        TokenHarborProvider(settings, _generation())
    assert info.value.kind is ErrorKind.CONFIG
    assert TOKEN_HARBOR_MODEL in info.value.message
    assert "paid fallback" in info.value.message.lower()


def test_tokenharbor_rejects_other_hosts_and_plain_http():
    settings = _settings()
    settings.base_url = "https://evil.example.com/v1"
    with pytest.raises(AIProviderError):
        TokenHarborProvider(settings, _generation())

    settings = _settings()
    settings.base_url = "http://tokenharbor.ai/v1"
    with pytest.raises(AIProviderError):
        TokenHarborProvider(settings, _generation())

    settings = _settings()
    settings.base_url = "https://tokenharbor.ai/other"
    with pytest.raises(AIProviderError):
        TokenHarborProvider(settings, _generation())


def test_config_rejects_paid_model_for_tokenharbor():
    with pytest.raises(ValidationError):
        ProviderSettings(base_url=TOKEN_HARBOR_BASE_URL, model="gpt-paid-model")
    # Custom providers may still use any model.
    custom = ProviderSettings(base_url="https://example.com/v1", model="local-model")
    assert custom.model == "local-model"


def test_factory_selects_tokenharbor_only_for_tokenharbor_host():
    assert is_tokenharbor(_settings())
    assert isinstance(create_provider(_settings(), _generation()), TokenHarborProvider)
    custom = ProviderSettings(base_url="https://example.com/v1", model="local-model")
    assert not is_tokenharbor(custom)
    assert not isinstance(create_provider(custom, _generation()), TokenHarborProvider)


def test_secret_resolution_prefers_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("TOKEN_HARBOR_API_KEY", "thk_env_key_value")
    monkeypatch.setenv("TOKEN_HARBOR_API_KEY_FILE", str(tmp_path / "secret.key"))
    (tmp_path / "secret.key").write_text("thk_file_key_value", encoding="utf-8")
    resolved = resolve_tokenharbor_key()
    assert resolved.key == "thk_env_key_value"
    assert "environment variable" in resolved.source
    assert "thk_env_key_value" not in resolved.source


def test_secret_resolution_reads_git_ignored_file(tmp_path, monkeypatch):
    monkeypatch.delenv("TOKEN_HARBOR_API_KEY", raising=False)
    secret = tmp_path / "secret.key"
    secret.write_text('TOKEN_HARBOR_API_KEY="thk_from_file_value"\n', encoding="utf-8")
    monkeypatch.setenv("TOKEN_HARBOR_API_KEY_FILE", str(secret))
    resolved = resolve_tokenharbor_key()
    assert resolved.key == "thk_from_file_value"
    assert "secret file" in resolved.source
    assert "thk_from_file_value" not in resolved.source


def test_secret_resolution_reads_bearer_syntax(tmp_path, monkeypatch):
    monkeypatch.delenv("TOKEN_HARBOR_API_KEY", raising=False)
    secret = tmp_path / "secret.key"
    secret.write_text("Bearer thk_bearer_key_value\n", encoding="utf-8")
    monkeypatch.setenv("TOKEN_HARBOR_API_KEY_FILE", str(secret))
    assert resolve_tokenharbor_key().key == "thk_bearer_key_value"


def test_secret_resolution_missing(tmp_path, monkeypatch):
    monkeypatch.delenv("TOKEN_HARBOR_API_KEY", raising=False)
    monkeypatch.delenv("TOKEN_HARBOR_API_KEY_FILE", raising=False)
    import core.secrets as secrets_module

    monkeypatch.setattr(
        secrets_module.ConfigManager,
        "default_data_dir",
        staticmethod(lambda: tmp_path / "empty"),
    )
    monkeypatch.setattr(secrets_module, "_REPO_SECRET", tmp_path / "missing.key")
    resolved = resolve_tokenharbor_key()
    assert resolved.available is False
    assert resolved.key == ""


def test_tokenharbor_key_is_never_written_to_config(tmp_path):
    manager = ConfigManager(tmp_path)
    config = AppConfig()
    config.provider.api_key = "fake_tokenharbor_key_for_test"
    manager.save(config)
    raw = (tmp_path / "config.json").read_text(encoding="utf-8")
    assert "fake_tokenharbor_key_for_test" not in raw
    assert manager.load().provider.api_key == ""


def test_worker_resolves_env_key_sends_only_free_model_and_reports_usage(qapp, monkeypatch):
    monkeypatch.setenv("TOKEN_HARBOR_API_KEY", "fake_tokenharbor_worker_key")
    captured: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "Hi there"},
                    }
                ],
                "usage": {"total_tokens": 9},
            },
        )

    request = AIRequest(_settings(), _generation(), 0, "Say hi")
    worker = AIRequestWorker(
        request, client=AIClient(transport=httpx.MockTransport(handler))
    )
    successes: list[tuple] = []
    failures: list[tuple] = []
    worker.succeeded.connect(lambda text, usage: successes.append((text, usage)))
    worker.failed.connect(lambda *args: failures.append(args))
    worker.start()
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        qapp.processEvents()
        if worker.isFinished() and (successes or failures):
            break
        time.sleep(0.01)
    qapp.processEvents()
    worker.wait(2000)

    assert failures == []
    assert successes == [("Hi there", 9)]
    assert len(captured) == 1
    sent = captured[0]
    assert str(sent.url) == "https://tokenharbor.ai/v1/chat/completions"
    assert sent.headers["Authorization"] == "Bearer fake_tokenharbor_worker_key"
    payload = sent.content.decode("utf-8")
    assert f'"model":"{TOKEN_HARBOR_MODEL}"' in payload.replace(" ", "")
    assert "some-paid-model" not in payload
    assert request.provider.api_key == ""  # never mutated or persisted
    worker.deleteLater()


def test_worker_missing_tokenharbor_key_fails_before_http(qapp, tmp_path, monkeypatch):
    monkeypatch.delenv("TOKEN_HARBOR_API_KEY", raising=False)
    monkeypatch.delenv("TOKEN_HARBOR_API_KEY_FILE", raising=False)
    import core.secrets as secrets_module

    monkeypatch.setattr(
        secrets_module.ConfigManager,
        "default_data_dir",
        staticmethod(lambda: tmp_path / "empty"),
    )
    monkeypatch.setattr(secrets_module, "_REPO_SECRET", tmp_path / "missing.key")

    called = []
    worker = AIRequestWorker(
        AIRequest(_settings(), _generation(), 0, "Say hi"),
        client=AIClient(
            transport=httpx.MockTransport(
                lambda request: called.append(request)
                or httpx.Response(200, json={"choices": [{"message": {"content": "x"}}]})
            )
        ),
    )
    failures: list[tuple] = []
    worker.failed.connect(lambda *args: failures.append(args))
    worker.start()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        qapp.processEvents()
        if worker.isFinished() and failures:
            break
        time.sleep(0.01)
    worker.wait(2000)
    assert failures
    assert failures[0][0] == ErrorKind.CONFIG.value
    assert "TOKEN_HARBOR_API_KEY" in failures[0][1]
    assert called == []
    worker.deleteLater()


def test_wrong_model_is_rejected_before_any_request(qapp, monkeypatch):
    monkeypatch.setenv("TOKEN_HARBOR_API_KEY", "fake_tokenharbor_wrong_model_key")
    called = []
    settings = _settings()
    settings.model = "paid-model"
    worker = AIRequestWorker(
        AIRequest(settings, _generation(), 0, "Say hi"),
        client=AIClient(
            transport=httpx.MockTransport(
                lambda request: called.append(request)
                or httpx.Response(200, json={"choices": [{"message": {"content": "x"}}]})
            )
        ),
    )
    failures: list[tuple] = []
    worker.failed.connect(lambda *args: failures.append(args))
    worker.start()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        qapp.processEvents()
        if worker.isFinished() and failures:
            break
        time.sleep(0.01)
    worker.wait(2000)
    assert failures and failures[0][0] == ErrorKind.CONFIG.value
    assert "paid fallback" in failures[0][1].lower()
    assert called == []
    worker.deleteLater()
