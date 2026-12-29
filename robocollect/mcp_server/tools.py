"""MCP tool and prompt registrations for RoboCollect Station."""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from ..bench import run_steady_state_benchmark
from ..calibration import run_virtual_charuco_verification
from ..faults.verify import verify_chaos_suite
from .backend import (
    SessionBackend,
    apply_session_and_sim_control,
    record_timed_episode,
    validate_output_dir,
)

_READ_ONLY = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True)
_MUTATE_SAFE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False)
_DESTRUCTIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False)


def _compact_snapshot(snap: dict[str, Any], mode_label: str) -> dict[str, Any]:
    return {
        "mode": mode_label,
        "app_version": snap.get("app_version"),
        "state": snap.get("state"),
        "output_dir": snap.get("output_dir"),
        "task_prompt": snap.get("task_prompt"),
        "sink_id": snap.get("sink_id"),
        "adapter": snap.get("adapter"),
        "preflight_passed": bool((snap.get("preflight") or {}).get("passed", False)),
        "preflight_failed_ids": (snap.get("preflight") or {}).get("failed_ids", []),
        "chaos": snap.get("chaos"),
        "telemetry": snap.get("telemetry"),
        "sync_status": snap.get("sync_status") or {},
        "calibration_source": (snap.get("calibration") or {}).get("source", "uncalibrated"),
        "strict_calib_sync": bool(snap.get("strict_calib_sync", False)),
        "scene_3d": snap.get("scene_3d") or {},
        "episodes_count": len(snap.get("episodes") or []),
        "episodes": snap.get("episodes"),
        "quarantined_runs": snap.get("quarantined_runs"),
        "recent_incidents": (snap.get("incidents") or [])[-8:],
    }


def _register_read_and_config_tools(
    mcp: FastMCP,
    backend: SessionBackend,
    robodata_resolver: Any,
) -> None:
    @mcp.tool(
        name="get_session_status",
        description=(
            "Inspect current RoboCollect session state, adapter, preflight, telemetry, "
            "committed episodes, and quarantined runs."
        ),
        annotations=_READ_ONLY,
    )
    def get_session_status() -> dict[str, Any]:
        return _compact_snapshot(backend.snapshot(), backend.mode_label)

    @mcp.tool(
        name="list_capabilities",
        description=(
            "List installed extras, available hardware/MuJoCo adapters, dataset sinks, "
            "and resolved RoboData CLI path."
        ),
        annotations=_READ_ONLY,
    )
    def list_capabilities() -> dict[str, Any]:
        return backend.capabilities(robodata_resolver())

    @mcp.tool(
        name="configure_session",
        description=(
            "Configure adapter (mujoco_arm, synthetic, webcam, gymnasium_sim), robot/env_id "
            "(franka_panda, so_arm100, aloha_bimanual), sink, fps, task_prompt, output_dir, "
            "or send simulation-only 3D IK teleop commands (blocked on real hardware adapters)."
        ),
        annotations=_MUTATE_SAFE,
    )
    def configure_session(
        adapter_id: str | None = None,
        env_id: str | None = None,
        sink_id: str | None = None,
        fps: int | None = None,
        task_prompt: str | None = None,
        output_dir: str | None = None,
        control_dx: float | None = None,
        control_dy: float | None = None,
        control_dz: float | None = None,
        gripper: float | None = None,
        control_mode: str | None = None,
    ) -> dict[str, Any]:
        extra = {
            k: v
            for k, v in {"dz": control_dz, "gripper": gripper, "mode": control_mode}.items()
            if v is not None
        }
        snap, blocked_reason = apply_session_and_sim_control(
            backend,
            cfg_kwargs={
                "adapter_id": adapter_id,
                "env_id": env_id,
                "sink_id": sink_id,
                "fps": fps,
                "task_prompt": task_prompt,
                "output_dir": output_dir,
            },
            control_dx=control_dx,
            control_dy=control_dy,
            extra=extra,
        )
        compact = _compact_snapshot(snap, backend.mode_label)
        if blocked_reason is not None:
            return {"ok": False, "blocked": True, "reason": blocked_reason, **compact}
        return compact

    @mcp.tool(
        name="run_preflight",
        description="Run the 8-point hardware/IO/sync/calib preflight gate (IDLE -> ARMED).",
        annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True),
    )
    def run_preflight() -> dict[str, Any]:
        return backend.run_preflight()


def _register_recording_tools(mcp: FastMCP, backend: SessionBackend) -> None:
    @mcp.tool(
        name="record_episode",
        description=(
            "Record an isolated LeRobot episode. Use mode='timed' (default) for bounded "
            "recording, or 'start'/'stop' for interactive chaos drills."
        ),
        annotations=_MUTATE_SAFE,
    )
    def record_episode(
        mode: Literal["timed", "start", "stop"] = "timed",
        duration_s: float = 2.0,
        task_prompt: str | None = None,
        auto_preflight: bool = True,
    ) -> dict[str, Any]:
        if mode == "start":
            return backend.start_recording(task_prompt=task_prompt)
        if mode == "stop":
            return backend.stop_recording()
        return record_timed_episode(
            backend,
            duration_s=duration_s,
            task_prompt=task_prompt,
            auto_preflight=auto_preflight,
        )

    @mcp.tool(
        name="run_verification",
        description=(
            "Run sandboxed deterministic chaos verification (C1-C6), steady-state benchmark, "
            "or virtual ChArUco Eye-to-Hand & Eye-in-Hand AX=XB calibration self-verification."
        ),
        annotations=_READ_ONLY,
    )
    def run_verification(
        suite: Literal["chaos", "bench", "calibration"] = "chaos",
        duration_s: float = 3.0,
        fps: int = 30,
        width: int = 320,
        height: int = 240,
        output_dir: str | None = None,
    ) -> dict[str, Any]:
        target = validate_output_dir(output_dir) if output_dir else None
        if suite == "calibration":
            return run_virtual_charuco_verification()
        if suite == "bench":
            return run_steady_state_benchmark(
                duration_s=max(1.0, min(60.0, float(duration_s))),
                fps=max(5, min(60, int(fps))),
                width=max(64, min(1920, int(width))),
                height=max(64, min(1080, int(height))),
                output_dir=target,
            )
        return verify_chaos_suite(work_root=target)


def _register_safety_tools(mcp: FastMCP, backend: SessionBackend) -> None:
    @mcp.tool(
        name="chaos_control",
        description=(
            "Configure C1-C5 fault injection flags or trigger C3 hard-kill on the active "
            "writer subprocess (action='kill_writer' requires confirm=True)."
        ),
        annotations=_DESTRUCTIVE,
    )
    def chaos_control(
        action: Literal["configure", "kill_writer"] = "configure",
        c1_camera_drop_s: float | None = None,
        c2_slow_disk_ms: float | None = None,
        c3_kill_writer_after_frames: int | None = None,
        c4_preflight_disk_low: bool | None = None,
        c4_preflight_encoder_fail: bool | None = None,
        c5_timestamp_spike: bool | None = None,
        confirm: bool = False,
    ) -> dict[str, Any]:
        if action == "kill_writer":
            if not confirm:
                return {
                    "ok": False,
                    "blocked": True,
                    "reason": (
                        "kill_writer terminates the active writer subprocess via SIGKILL; "
                        "re-call with confirm=True."
                    ),
                }
            return backend.kill_writer_now()
        patch = {
            k: v
            for k, v in {
                "c1_camera_drop_s": c1_camera_drop_s,
                "c2_slow_disk_ms": c2_slow_disk_ms,
                "c3_kill_writer_after_frames": c3_kill_writer_after_frames,
                "c4_preflight_disk_low": c4_preflight_disk_low,
                "c4_preflight_encoder_fail": c4_preflight_encoder_fail,
                "c5_timestamp_spike": c5_timestamp_spike,
            }.items()
            if v is not None
        }
        return backend.update_chaos(patch)

    @mcp.tool(
        name="recover_or_discard",
        description=(
            "Recover quarantined crash staging (action='recover') or atomically discard the "
            "last committed episode (action='discard_last', requires confirm=True)."
        ),
        annotations=_DESTRUCTIVE,
    )
    def recover_or_discard(
        action: Literal["recover", "discard_last"] = "recover",
        confirm: bool = False,
    ) -> dict[str, Any]:
        if action == "discard_last":
            if not confirm:
                return {
                    "ok": False,
                    "blocked": True,
                    "reason": (
                        "discard_last permanently deletes the latest committed episode; "
                        "re-call with confirm=True."
                    ),
                }
            return backend.discard_last()
        return backend.recover_quarantine()


def _register_prompts(mcp: FastMCP) -> None:
    @mcp.prompt(
        name="collect_and_verify_workflow",
        description="Guide collecting a clean LeRobot v2.1 episode and inspecting it in RoboData.",
    )
    def collect_and_verify_workflow(adapter_id: str = "synthetic", duration_s: float = 2.0) -> str:
        return (
            f"1. Call `list_capabilities` to verify adapter '{adapter_id}' is ready.\n"
            f"2. Call `configure_session(adapter_id='{adapter_id}')` and `run_preflight()`.\n"
            f"3. Call `record_episode(mode='timed', duration_s={duration_s})` to commit.\n"
            "4. Pass `output_dir` to RoboData Workbench MCP's `run_quality_check`."
        )

    @mcp.prompt(
        name="chaos_resilience_drill",
        description="Walk through C4 preflight block, C3 writer SIGKILL recovery, and C5 QC check.",
    )
    def chaos_resilience_drill() -> str:
        return (
            "1. Inject C4 via `chaos_control(c4_preflight_disk_low=True)` and verify block.\n"
            "2. Clear C4, arm via `run_preflight()`, start via `record_episode(mode='start')`.\n"
            "3. Trigger `chaos_control(action='kill_writer', confirm=True)` -> QUARANTINED.\n"
            "4. Call `recover_or_discard(action='recover')` and verify episodes stay intact."
        )


def register_robocollect_tools(
    mcp: FastMCP,
    backend: SessionBackend,
    robodata_resolver: Any,
) -> None:
    """Attach all 8 RoboCollect domain tools and 2 prompts to a FastMCP instance."""
    _register_read_and_config_tools(mcp, backend, robodata_resolver)
    _register_recording_tools(mcp, backend)
    _register_safety_tools(mcp, backend)
    _register_prompts(mcp)
