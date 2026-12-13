"""Token Harbor API key resolution.

The key is never part of the repository, configuration, logs, or build output.
Resolution order:

1. ``TOKEN_HARBOR_API_KEY``
2. a file named by ``TOKEN_HARBOR_API_KEY_FILE``
3. ``%LOCALAPPDATA%\\GhostCodeAI\\tokenharbor.key`` (respects GHOSTCODE_HOME)
4. ``<repo>\\.secrets\\tokenharbor.key`` (git-ignored development fallback)

Only a source description is ever returned to the UI, never the key itself.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from config.config_manager import ConfigManager
from config.defaults import (
    TOKEN_HARBOR_API_KEY_FILE_ENV,
    TOKEN_HARBOR_ENV_VAR,
    TOKEN_HARBOR_SECRET_NAME,
)

log = logging.getLogger(__name__)

_REPO_SECRET = Path(__file__).resolve().parents[1] / ".secrets" / TOKEN_HARBOR_SECRET_NAME


@dataclass(frozen=True)
class ResolvedKey:
    key: str
    source: str

    @property
    def available(self) -> bool:
        return bool(self.key)


def _clean_key(raw: str) -> str:
    """Accept raw keys, KEY=value lines, 'Bearer ...' and quoted values."""
    line = next((item.strip() for item in raw.splitlines() if item.strip()), "")
    if not line or line.startswith("#"):
        return ""
    if line.lower().startswith("export "):
        line = line[7:].strip()
    if "=" in line:
        name, value = line.split("=", 1)
        if name.strip().upper() in ("TOKEN_HARBOR_API_KEY", "TOKEN_HARBOR_KEY", "API_KEY"):
            line = value.strip()
    if line.lower().startswith("bearer "):
        line = line[7:].strip()
    line = line.strip().strip('"').strip("'").strip()
    if not line or any(char.isspace() for char in line):
        return ""
    if not (8 <= len(line) <= 4096):
        return ""
    return line


def _candidate_files() -> list[Path]:
    candidates: list[Path] = []
    explicit = os.environ.get(TOKEN_HARBOR_API_KEY_FILE_ENV)
    if explicit:
        candidates.append(Path(explicit).expanduser())
    candidates.append(ConfigManager.default_data_dir() / TOKEN_HARBOR_SECRET_NAME)
    candidates.append(_REPO_SECRET)
    unique: list[Path] = []
    seen: set[str] = set()
    for path in candidates:
        marker = str(path).lower()
        if marker not in seen:
            seen.add(marker)
            unique.append(path)
    return unique


def resolve_tokenharbor_key() -> ResolvedKey:
    direct = _clean_key(os.environ.get(TOKEN_HARBOR_ENV_VAR, ""))
    if direct:
        return ResolvedKey(direct, f"environment variable {TOKEN_HARBOR_ENV_VAR}")

    for path in _candidate_files():
        try:
            if not path.is_file():
                continue
            raw = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            log.debug("Could not read a Token Harbor secret file")
            continue
        key = _clean_key(raw)
        if key:
            return ResolvedKey(key, f"secret file {path}")
    return ResolvedKey("", "not found (set TOKEN_HARBOR_API_KEY or create tokenharbor.key)")
