"""Real-time non-blocking capture pacer feeding frames from adapter into isolated writer IPC."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

from ..adapters.protocol import CapturedStep, HardwareAdapter
from ..faults.protocol import FaultPipeline
from ..sync import EpisodeSyncAudit
from .state_machine import SessionState, SessionStateMachine
from .telemetry import TelemetryHub
from .writer_ipc import IsolatedWriterHandle


def _update_degraded_state(
    sm: SessionStateMachine,
    log_incident: Callable[[str, str], None],
    *,
    cam_dropped: bool,
    queue_ratio: float,
    sync_skewed: bool = False,
) -> None:
    if cam_dropped or queue_ratio >= 0.5 or sync_skewed:
        if sm.state == SessionState.RECORDING:
            if cam_dropped:
                reason = "camera_dropout"
            elif sync_skewed:
                reason = "sync_skew"
            else:
                reason = "queue_backpressure"
            sm.transition(SessionState.DEGRADED, reason=reason)
            if reason == "queue_backpressure":
                log_incident("chaos_c2", f"Queue high watermark ({int(queue_ratio * 100)}%)")
            elif reason == "sync_skew":
                log_incident("sync_skew", "Cross-stream timestamp skew exceeded max_skew_ms")
    elif sm.state == SessionState.DEGRADED and queue_ratio <= 0.25:
        sm.transition(SessionState.RECORDING, reason="degradation_cleared")


def _mark_writer_dead(
    sm: SessionStateMachine,
    log_incident: Callable[[str, str], None],
    writer: IsolatedWriterHandle,
) -> None:
    if sm.state in (SessionState.RECORDING, SessionState.DEGRADED):
        sm.transition(
            SessionState.QUARANTINED,
            reason="writer_subprocess_died",
            detail={"pid": writer.pid, "frames_written": writer.frames_written},
        )
        log_incident(
            "writer_crash", f"Writer pid={writer.pid} exited unexpectedly; staging quarantined."
        )


def run_capture_loop(
    *,
    fps: int,
    adapter: HardwareAdapter,
    writer: IsolatedWriterHandle,
    faults: FaultPipeline,
    sm: SessionStateMachine,
    telemetry: TelemetryHub,
    stop_event: threading.Event,
    on_step: Callable[[CapturedStep], None],
    log_incident: Callable[[str, str], None],
    sync_audit: EpisodeSyncAudit | None = None,
) -> None:
    """Execute paced hardware sampling loop until stop_event is set or writer dies."""
    dt = 1.0 / float(fps)
    t_start = time.perf_counter()
    prev_tick = t_start
    step_idx = 0
    ts_offset_s = 0.0

    while not stop_event.is_set():
        tick_start = time.perf_counter()
        writer.poll_status()
        if not writer.is_alive():
            _mark_writer_dead(sm, log_incident, writer)
            break

        step = adapter.read_step(step_idx, round(step_idx * dt + ts_offset_s, 6))
        outcome = faults.apply_step(step, step_idx)
        for kind, msg in outcome.incidents:
            log_incident(kind, msg)
        if outcome.kill_writer_now:
            writer.kill_hard()
            continue
        ts_offset_s += outcome.timestamp_shift_s

        on_step(step)
        sync_skewed = False
        if sync_audit is not None:
            sync_skewed = sync_audit.record(
                step_idx,
                skew_ms=step.sync_skew_ms,
                sync_mode=step.sync_mode,
                per_stream_offset_ms=step.per_stream_offset_ms,
            )
        writer.submit_frame(step_idx, step.timestamp_s, step.state, step.action, step.images)
        step_idx += 1

        step_ms = (time.perf_counter() - tick_start) * 1000.0
        fps_now = 1.0 / max(1e-4, tick_start - prev_tick) if step_idx > 1 else float(fps)
        prev_tick = tick_start
        q_depth = writer.queue_depth()
        q_ratio = q_depth / float(writer.queue_capacity)
        stream_dropped = outcome.camera_dropped or any(
            st in ("dropped", "stale") for st in step.camera_status.values()
        )
        _update_degraded_state(
            sm,
            log_incident,
            cam_dropped=stream_dropped,
            queue_ratio=q_ratio,
            sync_skewed=sync_skewed,
        )
        telemetry.record(
            elapsed_s=tick_start - t_start,
            actual_fps=min(fps_now, fps * 1.5),
            step_latency_ms=step_ms,
            writer_pid=writer.pid,
            writer_rss_mb=writer.last_rss_mb,
            writer_cpu_pct=writer.last_cpu_pct,
            queue_depth=q_depth,
            max_queue_depth=writer.max_queue_depth,
            frames_captured=step_idx,
            frames_written=writer.frames_written,
            frames_dropped=writer.frames_dropped,
            sync_skew_ms=step.sync_skew_ms,
        )
        sleep_s = (t_start + step_idx * dt) - time.perf_counter()
        if sleep_s > 0.0:
            stop_event.wait(timeout=sleep_s)
