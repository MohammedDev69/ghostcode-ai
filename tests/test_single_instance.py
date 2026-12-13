from __future__ import annotations

import time
import uuid

import pytest

from app.single_instance import SingleInstance, server_name


def _pump(qapp, predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    qapp.processEvents()
    return predicate()


def test_server_name_is_user_scoped():
    name = server_name()
    assert name.startswith("GhostCodeAI-")
    assert len(name) < 120


def test_second_instance_notifies_first(qapp):
    name = f"GhostCodeAI-test-{uuid.uuid4().hex}"
    first = SingleInstance(name)
    second = SingleInstance(name)
    activations = []
    first.activated.connect(lambda: activations.append(True))
    try:
        assert first.acquire() is True
        assert second.acquire() is False
        assert second.notify_existing("show") is True
        assert _pump(qapp, lambda: bool(activations)), "first instance did not receive 'show'"
    finally:
        first.close()
        second.close()


def test_shutdown_command(qapp):
    name = f"GhostCodeAI-test-{uuid.uuid4().hex}"
    first = SingleInstance(name)
    client = SingleInstance(name)
    events = []
    first.shutdown_requested.connect(lambda: events.append("exit"))
    try:
        assert first.acquire()
        assert client.notify_existing("exit")
        assert _pump(qapp, lambda: events == ["exit"])
    finally:
        first.close()
        client.close()


def test_notify_without_server_returns_false(qapp):
    instance = SingleInstance(f"GhostCodeAI-test-{uuid.uuid4().hex}")
    assert instance.notify_existing("show", timeout_ms=100) is False


def test_close_releases_the_name(qapp):
    name = f"GhostCodeAI-test-{uuid.uuid4().hex}"
    first = SingleInstance(name)
    assert first.acquire()
    first.close()
    qapp.processEvents()
    replacement = SingleInstance(name)
    try:
        assert _pump(qapp, lambda: replacement.acquire())
    finally:
        replacement.close()
