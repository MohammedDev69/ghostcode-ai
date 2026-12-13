from __future__ import annotations

import pytest

from app.state_manager import ALLOWED, AppState, InvalidTransition, StateManager


def test_initial_state_is_idle(qapp):
    manager = StateManager()
    assert manager.state is AppState.IDLE
    assert manager.previous is None


def test_happy_path_transitions(qapp):
    manager = StateManager()
    seen = []
    manager.state_changed.connect(lambda new, old: seen.append((new, old)))
    assert manager.transition(AppState.LISTENING) is AppState.LISTENING
    assert manager.transition(AppState.PROCESSING) is AppState.PROCESSING
    assert manager.transition(AppState.COMPLETED) is AppState.COMPLETED
    assert manager.transition(AppState.LISTENING) is AppState.LISTENING
    assert manager.previous is AppState.COMPLETED
    assert [new for new, _old in seen] == [
        AppState.LISTENING,
        AppState.PROCESSING,
        AppState.COMPLETED,
        AppState.LISTENING,
    ]


def test_cancel_paths(qapp):
    manager = StateManager()
    manager.transition(AppState.LISTENING)
    manager.transition(AppState.IDLE)
    manager.transition(AppState.PROCESSING)
    manager.transition(AppState.IDLE)
    assert manager.state is AppState.IDLE


def test_error_and_retry(qapp):
    manager = StateManager()
    manager.transition(AppState.PROCESSING)
    manager.transition(AppState.ERROR)
    manager.transition(AppState.PROCESSING)
    assert manager.state is AppState.PROCESSING


def test_idle_can_go_straight_to_processing(qapp):
    manager = StateManager()
    manager.transition(AppState.PROCESSING)
    assert manager.state is AppState.PROCESSING


def test_invalid_transition_raises_and_keeps_state(qapp):
    manager = StateManager()
    with pytest.raises(InvalidTransition):
        manager.transition(AppState.COMPLETED)
    assert manager.state is AppState.IDLE


def test_same_state_is_a_noop(qapp):
    manager = StateManager()
    events = []
    manager.state_changed.connect(lambda new, old: events.append(new))
    assert manager.transition(AppState.IDLE) is AppState.IDLE
    assert events == []


def test_reset_forces_state(qapp):
    manager = StateManager()
    manager.transition(AppState.PROCESSING)
    manager.reset(AppState.IDLE)
    assert manager.state is AppState.IDLE


def test_all_states_have_transition_rules():
    assert set(ALLOWED) == set(AppState)
    for targets in ALLOWED.values():
        assert targets
