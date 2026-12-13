"""Explicit, testable application state machine."""

from __future__ import annotations

from enum import Enum

from PySide6.QtCore import QObject, Signal


class AppState(Enum):
    IDLE = "idle"
    LISTENING = "listening"
    PROCESSING = "processing"
    COMPLETED = "completed"
    ERROR = "error"

    @property
    def label(self) -> str:
        return {
            AppState.IDLE: "Idle",
            AppState.LISTENING: "Listening",
            AppState.PROCESSING: "Processing",
            AppState.COMPLETED: "Completed",
            AppState.ERROR: "Error",
        }[self]


ALLOWED: dict[AppState, frozenset[AppState]] = {
    AppState.IDLE: frozenset({AppState.LISTENING, AppState.PROCESSING, AppState.ERROR}),
    AppState.LISTENING: frozenset({AppState.PROCESSING, AppState.IDLE, AppState.ERROR}),
    AppState.PROCESSING: frozenset({AppState.COMPLETED, AppState.ERROR, AppState.IDLE}),
    AppState.COMPLETED: frozenset({AppState.LISTENING, AppState.PROCESSING, AppState.IDLE, AppState.ERROR}),
    AppState.ERROR: frozenset({AppState.PROCESSING, AppState.LISTENING, AppState.IDLE}),
}


class InvalidTransition(RuntimeError):
    pass


class StateManager(QObject):
    state_changed = Signal(object, object)  # new_state, old_state

    def __init__(self, initial: AppState = AppState.IDLE, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._state = initial
        self._previous: AppState | None = None

    @property
    def state(self) -> AppState:
        return self._state

    @property
    def previous(self) -> AppState | None:
        return self._previous

    def can_transition(self, target: AppState) -> bool:
        return target in ALLOWED[self._state]

    def transition(self, target: AppState) -> AppState:
        if target == self._state:
            return self._state
        if not self.can_transition(target):
            raise InvalidTransition(f"Cannot go from {self._state.value} to {target.value}")
        self._previous = self._state
        self._state = target
        self.state_changed.emit(target, self._previous)
        return target

    def reset(self, target: AppState = AppState.IDLE) -> AppState:
        """Force a state change, used for cancellation and shutdown only."""
        if target != self._state:
            self._previous = self._state
            self._state = target
            self.state_changed.emit(target, self._previous)
        return target
