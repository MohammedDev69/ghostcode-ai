from __future__ import annotations

import logging
from pathlib import Path

from core.logging_setup import SecretFilter, configure_logging


def _flush():
    for handler in logging.getLogger().handlers:
        handler.flush()


def test_secret_filter_redacts_common_shapes():
    record = logging.LogRecord(
        "test",
        logging.INFO,
        __file__,
        1,
        "key=%s header=Bearer %s th=%s",
        ("sk-" + "abcdefghijklmnop", "abcdefghijklmnop", "thk_" + "live_" + "abcdefghijklmnop"),
        None,
    )
    SecretFilter().filter(record)
    message = record.getMessage()
    assert "sk-abcdefghijklmnop" not in message
    assert "abcdefghijklmnop" not in message
    assert "thk_live_abcdefghijklmnop" not in message


def test_log_file_never_contains_api_key(tmp_path: Path):
    log_file = configure_logging(tmp_path, level="DEBUG")
    logger = logging.getLogger("ghostcode.test")
    logger.info("Using api_key=sk-supersecret1234567890")
    logger.info("Authorization: Bearer abcdefghijklmnopqrstuvwxyz")
    _flush()
    content = log_file.read_text(encoding="utf-8")
    assert "sk-supersecret1234567890" not in content
    assert "abcdefghijklmnopqrstuvwxyz" not in content
    assert "***" in content


def test_logging_levels(tmp_path: Path):
    configure_logging(tmp_path, level="ERROR")
    assert logging.getLogger().level == logging.ERROR
    configure_logging(tmp_path, level="DEBUG", debug=True)
    assert logging.getLogger().level == logging.DEBUG


def test_reconfigure_closes_old_handlers(tmp_path: Path):
    configure_logging(tmp_path, level="INFO")
    first = list(logging.getLogger().handlers)
    configure_logging(tmp_path, level="INFO")
    second = list(logging.getLogger().handlers)
    assert len(second) <= 2
    assert not (set(map(id, first)) & set(map(id, second)))
