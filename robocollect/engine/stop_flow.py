"""Parent-side settlement of a writer's stop result (commit, drop-policy reject, or failure)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from .drop_policy import REJECT_REASON
from .recovery import quarantine_staging_run
from .state_machine import SessionState, SessionStateMachine


def settle_stop_result(
    result: dict[str, Any],
    *,
    sm: SessionStateMachine,
    dataset_root: Path,
    run_id: str | None,
    log_incident: Callable[[str, str], None],
) -> dict[str, Any]:
    """Apply the state transition for a finished episode and return the caller-facing result.

    A drop-policy reject is not a crash: the staging run is quarantined, the dataset is left
    untouched and the controller returns to ARMED with the preflight still valid.
    """
    if result.get("ok"):
        sm.transition(SessionState.ARMED, reason="episode_committed")
        return result
    if result.get("reason") == REJECT_REASON:
        report = quarantine_staging_run(dataset_root, run_id or "", reason=REJECT_REASON)
        sm.transition(SessionState.ARMED, reason="frame_drop_rejected")
        log_incident(
            "frame_drop_rejected",
            f"Episode rejected: {result.get('dropped_frames')}/{result.get('captured_frames')} "
            f"frames dropped (longest gap {result.get('max_gap')}); staging quarantined.",
        )
        return {**result, "quarantined_run": report.get("run_id")}
    sm.transition(SessionState.QUARANTINED, reason="finalize_failed")
    log_incident("finalize_failed", str(result.get("error", "unknown")))
    return result
