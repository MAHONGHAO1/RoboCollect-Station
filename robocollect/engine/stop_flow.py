"""Parent-side stop settlement, startup/explicit recovery, and writer spawning helpers."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..adapters.protocol import CapturedStep
from ..faults.builtin import ChaosConfig
from ..preflight import PreflightReport, run_preflight
from ..sinks.protocol import DatasetSink
from .config import SessionConfig
from .drop_policy import REJECT_REASON
from .pacer import run_capture_loop
from .recovery import list_pending_staging, quarantine_staging_run, recover_orphan_staging
from .state_machine import SessionState, SessionStateMachine
from .writer_ipc import IsolatedWriterHandle


def launch_capture_thread(
    *,
    run_id: str,
    adapter: Any,
    writer: IsolatedWriterHandle,
    faults: Any,
    sm: SessionStateMachine,
    telemetry: Any,
    stop_event: threading.Event,
    on_step: Callable[[Any], None],
    log_incident: Callable[[str, str], None],
    sync_audit: Any,
) -> threading.Thread:
    """Start the constant-rate capture daemon thread for one active run."""
    th = threading.Thread(
        target=run_capture_loop,
        kwargs={
            "fps": adapter.info().fps, "adapter": adapter, "writer": writer,
            "faults": faults, "sm": sm, "telemetry": telemetry, "stop_event": stop_event,
            "on_step": on_step, "log_incident": log_incident, "sync_audit": sync_audit,
        },
        name=f"rc-{run_id}",
        daemon=True,
    )
    th.start()
    return th


def run_startup_recovery(
    *,
    dataset_root: Path,
    sink: DatasetSink,
    sm: SessionStateMachine,
    log_incident: Callable[[str, str], None],
) -> None:
    """Recover pending staging runs and sweep orphans on session initialization."""
    pending = list_pending_staging(dataset_root)
    if pending:
        sm.transition(SessionState.RECOVERING, reason="startup_orphan_detected")
    rec = recover_orphan_staging(dataset_root, reason="startup_recovery", sink=sink)
    if pending:
        log_incident("recovery", f"Recovered {rec['recovered_count']} orphan run(s)")
        sm.transition(SessionState.IDLE, reason="startup_recovery_complete")
    if rec["orphan_sweep"]:
        swept = len(rec["orphan_sweep"]["files"])
        log_incident("orphan_sweep", f"Quarantined {swept} unreferenced file(s)")


def run_explicit_recovery(
    *,
    dataset_root: Path,
    sink: DatasetSink,
    sm: SessionStateMachine,
    chaos: ChaosConfig,
    log_incident: Callable[[str, str], None],
) -> dict[str, Any]:
    """Run operator-requested recovery from QUARANTINED / REVIEW_PENDING / IDLE."""
    recover_from = (SessionState.QUARANTINED, SessionState.IDLE, SessionState.REVIEW_PENDING)
    if sm.state in recover_from:
        sm.transition(SessionState.RECOVERING, reason="recovery_requested")
    rec = recover_orphan_staging(dataset_root, reason="explicit_recovery", sink=sink)
    chaos.c3_kill_writer_after_frames = 0
    if sm.state == SessionState.RECOVERING:
        sm.transition(SessionState.IDLE, reason="recovery_complete")
    sm.invalidate_preflight(reason="post_recovery_recheck_required")
    log_incident("recovery", f"Recovered {rec['recovered_count']} orphan run(s)")
    return rec


def spawn_writer_for_session(
    *,
    cfg: SessionConfig,
    adapter: Any,
    sink: DatasetSink,
    chaos: ChaosConfig,
    defer_commit: bool,
) -> tuple[str, IsolatedWriterHandle]:
    """Allocate the next episode job and launch an isolated writer subprocess."""
    run_id, job = cfg.build_sink_job(adapter=adapter, sink=sink)
    writer = IsolatedWriterHandle(
        job,
        initial_delay_ms=chaos.c2_slow_disk_ms,
        queue_capacity=cfg.queue_capacity,
        drop_policy=cfg.drop_policy(),
        defer_commit=defer_commit,
    )
    writer.start()
    return run_id, writer


def settle_stop_result(
    result: dict[str, Any],
    *,
    sm: SessionStateMachine,
    dataset_root: Path,
    run_id: str | None,
    log_incident: Callable[[str, str], None],
) -> dict[str, Any]:
    """Apply the state transition for a finished episode and return the caller-facing result."""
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


def execute_session_preflight(
    *,
    adapter: Any,
    dataset_root: Path,
    sink_id: str,
    strict_calib_sync: bool,
    faults: Any,
    sm: SessionStateMachine,
    log_incident: Callable[[str, str], None],
) -> tuple[PreflightReport, CapturedStep | None]:
    """Run hardware preflight gate and return (PreflightReport, initial CapturedStep | None)."""
    from .state_machine import InvalidStateError

    if sm.state not in (SessionState.IDLE, SessionState.ARMED):
        raise InvalidStateError(f"Cannot run preflight in state {sm.state.value}")
    sm.transition(SessionState.PREFLIGHT, reason="preflight_requested")
    overrides = faults.preflight_overrides()
    report = run_preflight(
        adapter,
        output_dir=dataset_root,
        sink_id=sink_id,
        inject_disk_low=overrides.get("inject_disk_low", False),
        inject_encoder_fail=overrides.get("inject_encoder_fail", False),
        strict_calib_sync=strict_calib_sync,
    )
    sm.record_preflight_result(report)
    if report.passed:
        step: CapturedStep = adapter.read_step(0, 0.0)
        return report, step
    failed = ", ".join(report.to_dict()["failed_ids"])
    log_incident("preflight_blocked", f"Preflight blocked: {failed}")
    return report, None


def run_discard_last(
    *,
    dataset_root: Path,
    sink: DatasetSink,
    sm: SessionStateMachine,
    log_incident: Callable[[str, str], None],
) -> dict[str, Any]:
    """Atomically discard the most recently committed episode when IDLE or ARMED."""
    from .file_lock import dataset_lock
    from .state_machine import InvalidStateError

    if sm.state not in (SessionState.IDLE, SessionState.ARMED):
        raise InvalidStateError(f"Cannot discard in state {sm.state.value}")
    with dataset_lock(dataset_root):
        res = sink.discard_last(dataset_root)
    if res.get("discarded"):
        log_incident("discard", f"Discarded episode #{res['episode_index']}")
    return res


def settle_finished_episode(
    result: dict[str, Any],
    *,
    job: Any,
    run_id: str | None,
    sink: DatasetSink,
    sm: SessionStateMachine,
    dataset_root: Path,
    chaos: ChaosConfig,
    review: Any,
    log_incident: Callable[[str, str], None],
    writer: IsolatedWriterHandle | None = None,
) -> dict[str, Any]:
    """Route deferred QC settlement or legacy direct settlement for a finished writer."""
    if result.get("ok") and result.get("deferred") and job is not None:
        bypass = (
            chaos.c1_camera_drop_s > 0.0
            or chaos.c2_slow_disk_ms > 0.0
            or chaos.c5_timestamp_spike
        )
        return dict(
            review.settle_deferred(
                result, job=job, sink=sink, sm=sm,
                bypass_red_block=bypass, log_incident=log_incident, writer=writer,
            )
        )
    return settle_stop_result(
        result, sm=sm, dataset_root=dataset_root, run_id=run_id, log_incident=log_incident
    )
