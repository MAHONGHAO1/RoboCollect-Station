"""Explicit finite state machine making failure and degradation first-class states."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import threading
from typing import Any

from ..preflight import PreflightReport


class SessionState(str, Enum):
    """All legal lifecycle states of a RoboCollect Station edge session."""

    IDLE = "IDLE"
    PREFLIGHT = "PREFLIGHT"
    ARMED = "ARMED"
    RECORDING = "RECORDING"
    DEGRADED = "DEGRADED"
    FINALIZING = "FINALIZING"
    QUARANTINED = "QUARANTINED"
    RECOVERING = "RECOVERING"


_ALLOWED_TRANSITIONS: dict[SessionState, set[SessionState]] = {
    SessionState.IDLE: {SessionState.PREFLIGHT, SessionState.RECOVERING},
    SessionState.PREFLIGHT: {SessionState.ARMED, SessionState.IDLE},
    SessionState.ARMED: {SessionState.RECORDING, SessionState.PREFLIGHT, SessionState.IDLE},
    SessionState.RECORDING: {
        SessionState.DEGRADED,
        SessionState.FINALIZING,
        SessionState.QUARANTINED,
    },
    SessionState.DEGRADED: {
        SessionState.RECORDING,
        SessionState.FINALIZING,
        SessionState.QUARANTINED,
    },
    SessionState.FINALIZING: {SessionState.IDLE, SessionState.ARMED, SessionState.QUARANTINED},
    SessionState.QUARANTINED: {SessionState.RECOVERING},
    SessionState.RECOVERING: {SessionState.IDLE},
}


class InvalidStateError(RuntimeError):
    """Raised when an operation violates session state or preflight gate invariants."""


@dataclass(frozen=True)
class TransitionEvent:
    """Immutable audit log entry for every state transition."""

    ts_iso: str
    from_state: str
    to_state: str
    reason: str
    detail: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ts_iso": self.ts_iso,
            "from_state": self.from_state,
            "to_state": self.to_state,
            "reason": self.reason,
            "detail": self.detail,
        }


class SessionStateMachine:
    """Thread-safe session state machine with preflight fingerprint binding."""

    def __init__(self, *, max_history: int = 200) -> None:
        self._lock = threading.Lock()
        self._state = SessionState.IDLE
        self._preflight: PreflightReport | None = None
        self._history: list[TransitionEvent] = []
        self._max_history = max_history

    @property
    def state(self) -> SessionState:
        with self._lock:
            return self._state

    @property
    def preflight(self) -> PreflightReport | None:
        with self._lock:
            return self._preflight

    def history(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            return [evt.to_dict() for evt in self._history[-limit:]]

    def transition(
        self,
        target: SessionState,
        *,
        reason: str,
        detail: dict[str, Any] | None = None,
    ) -> TransitionEvent:
        with self._lock:
            if target not in _ALLOWED_TRANSITIONS[self._state]:
                raise InvalidStateError(
                    f"Illegal transition {self._state.value} -> {target.value} ({reason})"
                )
            event = TransitionEvent(
                ts_iso=datetime.now(timezone.utc).isoformat(),
                from_state=self._state.value,
                to_state=target.value,
                reason=reason,
                detail=dict(detail or {}),
            )
            self._state = target
            self._history.append(event)
            if len(self._history) > self._max_history:
                self._history = self._history[-self._max_history :]
            return event

    def record_preflight_result(self, report: PreflightReport) -> SessionState:
        """Apply preflight outcome: ARMED only if all checks passed, else back to IDLE."""
        with self._lock:
            self._preflight = report
        target = SessionState.ARMED if report.passed else SessionState.IDLE
        self.transition(
            target,
            reason="preflight_passed" if report.passed else "preflight_blocked",
            detail={"failed_ids": [c.check_id for c in report.checks if not c.passed]},
        )
        return target

    def invalidate_preflight(self, *, reason: str = "config_changed") -> None:
        """Force re-running preflight whenever configuration mutates."""
        with self._lock:
            self._preflight = None
            if self._state == SessionState.ARMED:
                self._history.append(
                    TransitionEvent(
                        ts_iso=datetime.now(timezone.utc).isoformat(),
                        from_state=SessionState.ARMED.value,
                        to_state=SessionState.IDLE.value,
                        reason=reason,
                        detail={},
                    )
                )
                self._state = SessionState.IDLE

    def assert_can_start_recording(self, current_fingerprint: str) -> None:
        """Enforce non-bypassable preflight gate before launching writer subprocess."""
        with self._lock:
            if self._state != SessionState.ARMED:
                raise InvalidStateError(
                    f"Cannot start recording from state {self._state.value}; run preflight first."
                )
            if self._preflight is None or not self._preflight.passed:
                raise InvalidStateError("Preflight report missing or failed; recording blocked.")
            if self._preflight.config_fingerprint != current_fingerprint:
                self._state = SessionState.IDLE
                self._preflight = None
                raise InvalidStateError(
                    "Configuration changed after preflight; re-run preflight to arm."
                )
