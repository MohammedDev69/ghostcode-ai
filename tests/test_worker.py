from __future__ import annotations

import time

import httpx

from config.config_manager import GenerationSettings, ProviderSettings
from core.ai_client import AIClient
from core.worker import AIRequest, AIRequestWorker, ModelListWorker


def _provider(**overrides) -> ProviderSettings:
    data = {"base_url": "https://api.test/v1", "api_key": "sk-test-key-123456", "model": "m"}
    data.update(overrides)
    return ProviderSettings(**data)


def _generation() -> GenerationSettings:
    return GenerationSettings(temperature=0.1, max_tokens=64, timeout_seconds=5, extraction_strategy="auto")


def _run_worker(qapp, worker: AIRequestWorker, timeout: float = 8.0):
    successes: list[tuple[str, object]] = []
    failures: list[tuple] = []
    worker.succeeded.connect(lambda text, usage: successes.append((text, usage)))
    worker.failed.connect(lambda *args: failures.append(args))
    worker.start()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if worker.isFinished() and (successes or failures):
            break
        time.sleep(0.01)
    qapp.processEvents()
    worker.wait(2000)
    return successes, failures


def test_worker_returns_model_text(qapp):
    def handler(request):
        return httpx.Response(200, json={"choices": [{"message": {"content": "print('real')"}}]})

    worker = AIRequestWorker(
        AIRequest(_provider(), _generation(), 0, "write code"),
        client=AIClient(transport=httpx.MockTransport(handler)),
    )
    successes, failures = _run_worker(qapp, worker)
    assert failures == []
    assert successes == [("print('real')", None)]
    worker.deleteLater()


def test_worker_reports_auth_failure(qapp):
    def handler(request):
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    worker = AIRequestWorker(
        AIRequest(_provider(), _generation(), 0, "write code"),
        client=AIClient(transport=httpx.MockTransport(handler)),
    )
    successes, failures = _run_worker(qapp, worker)
    assert successes == []
    assert len(failures) == 1
    kind, message, retryable = failures[0]
    assert kind == "auth"
    assert "bad key" in message
    worker.deleteLater()


def test_worker_missing_configuration_fails_cleanly(qapp):
    worker = AIRequestWorker(AIRequest(_provider(model=""), _generation(), 0, "x"))
    successes, failures = _run_worker(qapp, worker)
    assert successes == []
    assert failures[0][0] == "config"
    worker.deleteLater()


def test_worker_cancel_before_start(qapp):
    called = []

    def handler(request):
        called.append(True)
        return httpx.Response(200, json={})

    worker = AIRequestWorker(
        AIRequest(_provider(), _generation(), 0, "x"),
        client=AIClient(transport=httpx.MockTransport(handler)),
    )
    worker.cancel()
    successes, failures = _run_worker(qapp, worker)
    assert successes == []
    assert failures[0][0] == "cancelled"
    assert called == []
    worker.deleteLater()


def test_model_list_worker_success(qapp):
    def handler(request):
        assert request.method == "GET"
        return httpx.Response(200, json={"data": [{"id": "m"}, {"id": "deepseek-v4.1-flash:free"}]})

    worker = ModelListWorker(_provider(), client=AIClient(transport=httpx.MockTransport(handler)))
    results: list[object] = []
    errors: list[str] = []
    worker.models_ready.connect(lambda models: results.append(models))
    worker.failed.connect(errors.append)
    worker.start()
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        qapp.processEvents()
        if worker.isFinished() and (results or errors):
            break
        time.sleep(0.01)
    qapp.processEvents()
    worker.wait(2000)
    assert errors == []
    assert results == [["m", "deepseek-v4.1-flash:free"]]
    worker.deleteLater()
