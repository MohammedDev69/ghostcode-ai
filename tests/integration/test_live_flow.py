"""End-to-end Windows integration test.

Skipped unless GHOSTCODE_RUN_INTEGRATION=1 because it drives the real desktop:
it launches GhostCode AI in tray mode, focuses its own temporary window, sends
the global hotkey and literal keystrokes, receives a response from a local mock
OpenAI-compatible server, and checks the clipboard.

No network access and no real API key are involved.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
REQUEST_TEXT = "code please"
CODE = "print('hello from mock')"

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("GHOSTCODE_RUN_INTEGRATION") != "1",
        reason="Set GHOSTCODE_RUN_INTEGRATION=1 to drive the real desktop",
    ),
    pytest.mark.skipif(sys.platform != "win32", reason="Windows desktop only"),
]


class MockProvider(BaseHTTPRequestHandler):
    requests: list[dict] = []

    def do_POST(self):  # noqa: N802 - http.server API
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        try:
            payload = json.loads(body)
        except json.JSONDecodeError:
            payload = {}
        type(self).requests.append(payload)
        response = {
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "stop",
                    "message": {"role": "assistant", "content": f"```python\n{CODE}\n```"},
                }
            ]
        }
        encoded = json.dumps(response).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def log_message(self, *args):
        pass


def _wait_for_log(log_file: Path, needle: str, timeout: float = 20.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if log_file.exists():
            text = log_file.read_text(encoding="utf-8", errors="replace")
            if needle in text:
                return True
        time.sleep(0.2)
    return False


def test_live_hotkey_capture_api_clipboard(tmp_path: Path):
    from config.config_manager import AppConfig, ConfigManager
    from config.defaults import DEFAULT_CANCEL_HOTKEY, DEFAULT_HOTKEY

    server = ThreadingHTTPServer(("127.0.0.1", 0), MockProvider)
    port = server.server_address[1]
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()

    data_dir = tmp_path / "data"
    manager = ConfigManager(data_dir)
    config = AppConfig()
    config.provider.base_url = f"http://127.0.0.1:{port}/v1"
    config.provider.model = "mock-model"
    config.provider.api_key = "sk-mock-integration-key"
    config.generation.timeout_seconds = 10
    config.advanced.retry_count = 0
    config.keyboard.global_hotkey = DEFAULT_HOTKEY
    config.keyboard.cancel_hotkey = DEFAULT_CANCEL_HOTKEY
    config.generation.extraction_strategy = "auto"
    manager.save(config)

    env = os.environ.copy()
    env["GHOSTCODE_HOME"] = str(data_dir)
    env.pop("QT_QPA_PLATFORM", None)
    env["PYTHONPATH"] = str(ROOT)

    frozen = os.environ.get("GHOSTCODE_APP_EXE")
    if frozen:
        launch = [frozen]
        shutdown_command = [frozen, "--shutdown"]
    else:
        launch = [sys.executable, str(ROOT / "main.py")]
        shutdown_command = [sys.executable, str(ROOT / "main.py"), "--shutdown"]

    app = subprocess.Popen(
        launch,
        cwd=ROOT,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    report_path = tmp_path / "driver.json"
    log_file = data_dir / "logs" / "ghostcode.log"
    try:
        assert _wait_for_log(log_file, "Global hotkeys active"), "App did not register hotkeys"
        driver = subprocess.run(
            [
                sys.executable,
                str(ROOT / "build" / "live_driver.py"),
                str(report_path),
                CODE,
                REQUEST_TEXT,
            ],
            cwd=ROOT,
            env={key: value for key, value in env.items() if key != "QT_QPA_PLATFORM"},
            timeout=45,
        )
        report = json.loads(report_path.read_text(encoding="utf-8")) if report_path.exists() else {}
        stderr = b""
        if driver.returncode != 0:
            stderr = driver.stderr or b""
        assert report.get("ok") is True, f"driver exit={driver.returncode} report={report} stderr={stderr}"
        assert CODE in report.get("clipboard", "").replace("\r\n", "\n")
        assert MockProvider.requests, "The mock provider never received a request"
        messages = MockProvider.requests[-1]["messages"]
        captured = messages[-1]["content"]
        assert captured.strip(), "The captured input was empty"
        assert REQUEST_TEXT in captured
        typed = report.get("typed", "")
        if typed:
            # The target field may receive stray OS keystrokes; the important
            # invariant is that the captured request reached the provider.
            assert REQUEST_TEXT in typed
    finally:
        try:
            subprocess.run(
                shutdown_command,
                cwd=ROOT,
                env=env,
                timeout=15,
                capture_output=True,
            )
            app.wait(timeout=10)
        except Exception:
            app.kill()
        server.shutdown()
        server.server_close()
