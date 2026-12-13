"""Live Token Harbor verification (opt-in, real network).

Run with:
    $env:GHOSTCODE_RUN_TOKENHARBOR_LIVE = "1"
    .\\.venv\\Scripts\\python.exe -m pytest tests\\integration\\test_tokenharbor_live.py -q -s

Reads the key from TOKEN_HARBOR_API_KEY, TOKEN_HARBOR_API_KEY_FILE, or the
local tokenharbor.key file.  Never prints the key.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from config.config_manager import GenerationSettings, ProviderSettings
from config.defaults import TOKEN_HARBOR_BASE_URL, TOKEN_HARBOR_MODEL
from core.ai_client import AIClient
from core.secrets import resolve_tokenharbor_key
from providers.tokenharbor import TokenHarborProvider

ROOT = Path(__file__).resolve().parents[2]

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("GHOSTCODE_RUN_TOKENHARBOR_LIVE") != "1",
        reason="Set GHOSTCODE_RUN_TOKENHARBOR_LIVE=1 for the live Token Harbor check",
    ),
    pytest.mark.skipif(sys.platform != "win32", reason="Windows workspace test"),
]


def _key_or_skip():
    resolved = resolve_tokenharbor_key()
    if not resolved.available:
        pytest.skip("No Token Harbor key available (env or local secret file)")
    return resolved


def _wait_for_log(log_file: Path, needle: str, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if log_file.exists():
            if needle in log_file.read_text(encoding="utf-8", errors="replace"):
                return True
        time.sleep(0.2)
    return False


def test_live_tokenharbor_free_model_and_usage():
    resolved = _key_or_skip()
    settings = ProviderSettings(
        base_url=TOKEN_HARBOR_BASE_URL,
        model=TOKEN_HARBOR_MODEL,
        api_key=resolved.key,
    )
    generation = GenerationSettings(
        system_prompt="You are a helpful assistant.",
        temperature=0.7,
        max_tokens=64,
        timeout_seconds=30,
        extraction_strategy="auto",
    )
    provider = TokenHarborProvider(settings, generation)
    client = AIClient()

    models = asyncio.run(client.list_models(provider, timeout=25))
    assert TOKEN_HARBOR_MODEL in models, f"Free model not listed: {models[:10]}"
    print(f"models endpoint OK ({len(models)} models; free model present)")

    text = asyncio.run(
        client.complete(
            provider,
            system_prompt=generation.system_prompt,
            user_text="Say hi",
            timeout=30,
            retry_count=0,
        )
    )
    assert text.strip(), "Token Harbor returned an empty answer"
    if provider.last_usage is not None:
        print(f"chat completion OK ({len(text)} chars, {provider.last_usage} total tokens)")
    else:
        print(f"chat completion OK ({len(text)} chars, usage omitted by provider)")


def test_live_app_hotkey_flow_uses_tokenharbor(tmp_path: Path):
    """Launch GhostCode AI (source or frozen), type a request via the global
    hotkey, and verify real Token Harbor code reaches the clipboard."""
    resolved = _key_or_skip()
    from config.config_manager import AppConfig, ConfigManager

    data_dir = tmp_path / "data"
    manager = ConfigManager(data_dir)
    config = AppConfig()
    config.advanced.retry_count = 0
    config.generation.max_tokens = 512
    config.generation.timeout_seconds = 40
    manager.save(config)

    env = os.environ.copy()
    env["GHOSTCODE_HOME"] = str(data_dir)
    env["PYTHONPATH"] = str(ROOT)
    env["TOKEN_HARBOR_API_KEY"] = resolved.key
    env.pop("QT_QPA_PLATFORM", None)

    frozen = os.environ.get("GHOSTCODE_APP_EXE")
    if frozen:
        launch = [frozen]
        shutdown = [frozen, "--shutdown"]
    else:
        launch = [sys.executable, str(ROOT / "main.py")]
        shutdown = [sys.executable, str(ROOT / "main.py"), "--shutdown"]

    app = subprocess.Popen(
        launch,
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    report_path = tmp_path / "tokenharbor-driver.json"
    log_file = data_dir / "logs" / "ghostcode.log"
    try:
        assert _wait_for_log(log_file, "Global hotkeys active"), "App did not register hotkeys"
        driver = subprocess.run(
            [
                sys.executable,
                str(ROOT / "build" / "live_driver.py"),
                str(report_path),
                "",
                "write hello world in python",
            ],
            cwd=ROOT,
            env={key: value for key, value in env.items() if key != "QT_QPA_PLATFORM"},
            timeout=70,
        )
        report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}
        assert report.get("ok") is True, f"driver exit={driver.returncode} report={report}"
        clipboard = report.get("clipboard", "").replace("\r\n", "\n")
        assert clipboard.strip(), "No code reached the clipboard"
        assert "print" in clipboard.lower(), f"Unexpected Token Harbor output: {clipboard[:300]!r}"
        print(f"app hotkey flow OK ({len(clipboard)} characters of code)")
    finally:
        try:
            subprocess.run(
                shutdown,
                cwd=ROOT,
                env=env,
                timeout=20,
                capture_output=True,
            )
            app.wait(timeout=12)
        except Exception:
            app.kill()

