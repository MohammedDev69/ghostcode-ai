"""Logging setup with rotation and secret redaction.

Captured user input is never logged.  Log records pass through a redaction
filter that removes anything shaped like an API key before touching disk.
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import re
import sys
from pathlib import Path

_REDACTIONS = (
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b"),
    re.compile(r"\bthk_(?:live|test)_[A-Za-z0-9_\-]{8,}\b", re.IGNORECASE),
    re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{8,}\b", re.IGNORECASE),
    re.compile(r"(?i)(api[_-]?key\s*[=:]\s*)[^\s,;\"']+"),
)


class SecretFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - malformed record
            return True
        cleaned = message
        for pattern in _REDACTIONS:
            cleaned = pattern.sub(lambda m: (m.group(1) if m.groups() else "") + "***", cleaned)
        if cleaned != message:
            record.msg = cleaned
            record.args = ()
        return True


def configure_logging(log_dir: Path, level: str = "INFO", debug: bool = False) -> Path:
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "ghostcode.log"
    numeric = logging.DEBUG if debug else getattr(logging, str(level).upper(), logging.INFO)

    root = logging.getLogger()
    root.setLevel(numeric)
    for handler in list(root.handlers):
        root.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    formatter = logging.Formatter(
        "%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_handler = logging.handlers.RotatingFileHandler(
        log_file, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler.addFilter(SecretFilter())
    root.addHandler(file_handler)

    # A windowed executable has no console; stderr may not exist.
    if sys.stderr is not None and getattr(sys.stderr, "isatty", lambda: False)():
        console = logging.StreamHandler(sys.stderr)
        console.setFormatter(formatter)
        console.addFilter(SecretFilter())
        root.addHandler(console)

    logging.getLogger(__name__).debug("Logging initialised at %s (level=%s)", log_file, numeric)
    return log_file
