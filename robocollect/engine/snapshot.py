"""Read-only snapshot and configuration builder helpers for EdgeSessionController."""

from __future__ import annotations

from typing import Any

from ..adapters.protocol import CapturedStep, HardwareAdapter
from ..adapters.registry import list_adapters
from ..faults.builtin import ChaosConfig
from ..sinks.protocol import DatasetSink
from ..sinks.registry import list_sinks
from ..version import APP_VERSION
from .config import SessionConfig
from .recovery import list_quarantined_runs
from .review_gate import ReviewGateManager
from .state_machine import SessionStateMachine
from .telemetry import TelemetryHub


def build_session_snapshot(
    *,
    cfg: SessionConfig,
    adapter: HardwareAdapter,
    sink: DatasetSink,
    sm: SessionStateMachine,
    chaos: ChaosConfig,
    telemetry: TelemetryHub,
    latest_step: CapturedStep | None,
    active_run_id: str | None,
    active_episode_index: int | None,
    incidents: list[dict[str, Any]],
    last_receipt: dict[str, Any] | None,
    review_gate: ReviewGateManager | None = None,
) -> dict[str, Any]:
    """Assemble pure read-only JSON snapshot for GET /api/state and WebSocket telemetry."""
    pf = sm.preflight.to_dict() if sm.preflight else None
    cam_status = dict(latest_step.camera_status) if latest_step else {}
    joints = (
        [round(float(v), 4) for v in latest_step.state.tolist()]
        if latest_step is not None
        else []
    )
    return {
        "app_version": APP_VERSION,
        "state": sm.state.value,
        "output_dir": str(cfg.paths.root),
        "task_prompt": cfg.task_prompt,
        "sink_id": sink.sink_id,
        "available_sinks": list_sinks(),
        "active_run_id": active_run_id,
        "active_episode_index": active_episode_index,
        "adapter": adapter.info().to_dict(),
        "available_adapters": [a.to_dict() for a in list_adapters(fps=cfg.fps)],
        "preflight": pf,
        "chaos": chaos.to_dict(),
        "telemetry": telemetry.latest,
        "telemetry_history": telemetry.history(),
        "camera_status": cam_status,
        "joint_preview": joints,
        "scene_3d": dict(latest_step.extras) if latest_step is not None else {},
        "sync_status": adapter.get_sync_status(),
        "calibration": adapter.get_calibration(),
        "strict_calib_sync": cfg.strict_calib_sync,
        "episodes": sink.list_episodes(cfg.paths.root),
        "quarantined_runs": list_quarantined_runs(cfg.paths.root),
        "incidents": incidents,
        "transitions": sm.history(limit=25),
        "last_receipt": last_receipt,
        **(review_gate.state_dict(cfg.task_prompt) if review_gate is not None else {}),
    }
