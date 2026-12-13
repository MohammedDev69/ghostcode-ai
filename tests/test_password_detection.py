from __future__ import annotations

from windows.password_detection import (
    FocusedElementProbe,
    PasswordWatch,
    is_focused_element_password,
)


def test_probe_does_not_crash_without_a_focus():
    probe = FocusedElementProbe()
    try:
        result = probe.check()
    finally:
        probe.close()
    assert result is None or isinstance(result, bool)


def test_one_shot_probe_returns_optional_bool():
    result = is_focused_element_password()
    assert result is None or isinstance(result, bool)


def test_probe_close_is_idempotent():
    probe = FocusedElementProbe()
    probe.check()
    probe.close()
    probe.close()


def test_password_watch_starts_and_stops():
    calls = []
    watch = PasswordWatch(interval=0.05)
    watch.start(lambda: calls.append(True))
    watch.stop()
    watch.stop()  # idempotent
    assert calls == []
