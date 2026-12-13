"""Application-wide constants and default configuration values.

The shipped default profile targets Token Harbor's free model.  Generic
OpenAI-compatible providers remain supported, but no API key is ever stored
here.
"""

from __future__ import annotations

APP_NAME = "GhostCode AI"
APP_SHORT_NAME = "GhostCodeAI"
APP_DIR_NAME = "GhostCodeAI"
APP_ORGANIZATION = "GhostCode"
APP_VERSION = "1.0.0"
APP_USER_MODEL_ID = "GhostCode.AI.1"
APP_DATA_ENV = "GHOSTCODE_HOME"

CONFIG_SCHEMA_VERSION = 1

DEFAULT_HOTKEY = "CTRL+SHIFT+G"
DEFAULT_CANCEL_HOTKEY = "CTRL+SHIFT+X"

# Token Harbor integration.  Only this free model is ever requested; there is
# intentionally no paid fallback anywhere in the codebase.
TOKEN_HARBOR_HOST = "tokenharbor.ai"
TOKEN_HARBOR_BASE_URL = "https://tokenharbor.ai/v1"
TOKEN_HARBOR_MODEL = "deepseek-v4.1-flash:free"
TOKEN_HARBOR_ENV_VAR = "TOKEN_HARBOR_API_KEY"
TOKEN_HARBOR_API_KEY_FILE_ENV = "TOKEN_HARBOR_API_KEY_FILE"
TOKEN_HARBOR_SECRET_NAME = "tokenharbor.key"

DEFAULT_PROVIDER_NAME = "Token Harbor"

DEFAULT_SYSTEM_PROMPT = """You are an expert software engineer. Analyze the user's request and produce the complete, correct, executable code required to fulfill it.

Return ONLY the code.
Do not include explanations, introductions, conclusions, Markdown headings, conversational text, or unnecessary comments.
Do not wrap a single file in Markdown code fences.
Preserve required syntax, formatting, indentation, imports, and dependencies.

If the task requires multiple files, return one Markdown code fence per file, with the file path as the fence language tag (for example ```src/main.py), and put nothing outside the fences.
If the request is too ambiguous to implement safely, ask one short clarifying question instead of silently omitting files."""

INPUT_MODES = ("keyboard", "clipboard", "selection")
EXTRACTION_STRATEGIES = ("auto", "single", "multi", "raw")
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")

EXIT_OK = 0
EXIT_ALREADY_RUNNING = 3
EXIT_SELF_TEST_FAILED = 4
