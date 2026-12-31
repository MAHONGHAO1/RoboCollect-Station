"""Deterministic 6-scenario chaos regression suite (C1-C6) for CLI and CI verification."""

from __future__ import annotations

import tempfile
import time
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from ..engine.session import EdgeSessionController
from ..engine.state_machine import InvalidStateError
from ..sinks.lerobot_v21_sink import LeRobotV21Sink
from ..verify import verify_dataset

DROP_REJECT_REASON = "frame_drop_threshold_exceeded"


def _run_c1_camera_drop(base_dir: Path) -> dict[str, Any]:
    ctrl = EdgeSessionController(output_dir=base_dir / "c1", fps=30, width=160, height=120)
    try:
        ctrl.run_preflight()
        ctrl.update_chaos({"c1_camera_drop_s": 0.4})
        ctrl.start_recording(task_prompt="chaos_c1_camera_drop")
        saw_degraded = False
        deadline = time.monotonic() + 2.5
        while time.monotonic() < deadline:
            cur_state = ctrl.state.value
            if cur_state == "DEGRADED":
                saw_degraded = True
            if saw_degraded and cur_state == "RECORDING":
                break
            time.sleep(0.05)
        result = ctrl.stop_recording()
        return {
            "id": "C1",
            "name": "camera_dropout_recovery",
            "passed": bool(result.get("ok")) and saw_degraded,
            "saw_degraded": saw_degraded,
            "frames_written": result.get("frames_written", 0),
        }
    finally:
        ctrl.shutdown()


def _run_c2_slow_disk_backpressure(base_dir: Path) -> dict[str, Any]:
    ctrl = EdgeSessionController(
        output_dir=base_dir / "c2", fps=30, width=160, height=120, queue_capacity=12
    )
    try:
        ctrl.run_preflight()
        ctrl.update_chaos({"c2_slow_disk_ms": 95.0})
        ctrl.start_recording(task_prompt="chaos_c2_slow_disk")
        time.sleep(1.1)
        mid_snap = ctrl.snapshot()
        ctrl.update_chaos({"c2_slow_disk_ms": 0.0})
        result = ctrl.stop_recording()
        max_depth = int(mid_snap["telemetry"]["max_queue_depth"])
        rss_mb = float(result.get("rss_mb", mid_snap["telemetry"]["writer_rss_mb"]))
        # Under the W1 frame-drop policy a heavily-dropped episode is either committed with
        # filled slots or rejected+quarantined; both are valid as long as the dataset verifies.
        handled = bool(result.get("ok")) or result.get("reason") == DROP_REJECT_REASON
        return {
            "id": "C2",
            "name": "slow_disk_bounded_backpressure",
            "passed": handled and max_depth >= 6 and rss_mb < 300.0,
            "commit_outcome": "committed" if result.get("ok") else str(result.get("reason")),
            "max_queue_depth": max_depth,
            "queue_capacity": 12,
            "writer_rss_mb": rss_mb,
            "frames_dropped": mid_snap["telemetry"]["frames_dropped"],
        }
    finally:
        ctrl.shutdown()


def _run_c3_writer_sigkill_recovery(base_dir: Path) -> dict[str, Any]:
    ds_dir = base_dir / "c3"
    ctrl = EdgeSessionController(output_dir=ds_dir, fps=30, width=160, height=120)
    try:
        ctrl.run_preflight()
        ctrl.start_recording(task_prompt="baseline_before_crash")
        time.sleep(0.55)
        ep0 = ctrl.stop_recording()

        ctrl.run_preflight()
        ctrl.update_chaos({"c3_kill_writer_after_frames": 8})
        ctrl.start_recording(task_prompt="crashed_episode")
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline and ctrl.state.value != "QUARANTINED":
            time.sleep(0.05)
        quarantined = ctrl.state.value == "QUARANTINED"
        rec = ctrl.recover_quarantine()
        committed = LeRobotV21Sink().list_episodes(ds_dir)
        passed = (
            bool(ep0.get("ok"))
            and quarantined
            and rec["recovered_count"] >= 1
            and len(committed) == 1
            and committed[0]["episode_index"] == 0
        )
        return {
            "id": "C3",
            "name": "writer_sigkill_atomic_recovery",
            "passed": passed,
            "quarantined": quarantined,
            "recovered_count": rec["recovered_count"],
            "committed_episodes_intact": len(committed),
        }
    finally:
        ctrl.shutdown()


def _run_c4_preflight_block(base_dir: Path) -> dict[str, Any]:
    ctrl = EdgeSessionController(output_dir=base_dir / "c4", fps=30, width=160, height=120)
    try:
        ctrl.update_chaos({"c4_preflight_disk_low": True})
        report = ctrl.run_preflight()
        blocked_start = False
        try:
            ctrl.start_recording(task_prompt="should_fail")
        except InvalidStateError:
            blocked_start = True
        failed_ids = report.to_dict()["failed_ids"]
        return {
            "id": "C4",
            "name": "preflight_gate_hard_block",
            "passed": (not report.passed) and blocked_start and ("disk_headroom" in failed_ids),
            "failed_ids": failed_ids,
            "start_rejected": blocked_start,
        }
    finally:
        ctrl.shutdown()


def _run_c5_bad_episode_injection(base_dir: Path) -> dict[str, Any]:
    ds_dir = base_dir / "c5"
    ctrl = EdgeSessionController(output_dir=ds_dir, fps=30, width=160, height=120)
    try:
        ctrl.run_preflight()
        ctrl.update_chaos({"c5_timestamp_spike": True})
        ctrl.start_recording(task_prompt="chaos_c5_bad_episode")
        time.sleep(0.85)
        result = ctrl.stop_recording()
        pq_path = ds_dir / "data" / "chunk-000" / "episode_000000.parquet"
        table = pq.read_table(pq_path)
        ts = table["timestamp"].to_pylist()
        max_dt = max((ts[i] - ts[i - 1]) for i in range(1, len(ts))) if len(ts) > 1 else 0.0
        return {
            "id": "C5",
            "name": "intentional_timestamp_spike_for_robodata",
            "passed": bool(result.get("ok")) and max_dt > 0.3,
            "max_timestamp_gap_s": round(max_dt, 4),
            "frames_written": len(ts),
        }
    finally:
        ctrl.shutdown()


def _run_c6_discard_last_rollback(base_dir: Path) -> dict[str, Any]:
    ds_dir = base_dir / "c6"
    ctrl = EdgeSessionController(output_dir=ds_dir, fps=30, width=160, height=120)
    try:
        for idx in range(2):
            ctrl.run_preflight()
            ctrl.start_recording(task_prompt=f"ep_{idx}")
            time.sleep(0.45)
            res = ctrl.stop_recording()
            if not res.get("ok"):
                return {"id": "C6", "name": "atomic_discard_last", "passed": False}
        discard = ctrl.discard_last()
        remaining = LeRobotV21Sink().list_episodes(ds_dir)
        passed = (
            bool(discard.get("discarded"))
            and discard.get("episode_index") == 1
            and len(remaining) == 1
            and remaining[0]["episode_index"] == 0
        )
        return {
            "id": "C6",
            "name": "atomic_discard_last",
            "passed": passed,
            "remaining_episodes": len(remaining),
        }
    finally:
        ctrl.shutdown()


def _attach_verify(base_dir: Path, scenario: dict[str, Any]) -> dict[str, Any]:
    """Gate each scenario on the dataset invariant checker (C5 must show only timestamp_grid)."""
    report = verify_dataset(base_dir / str(scenario["id"]).lower())
    if scenario["id"] == "C5":
        verify_passed = bool(report.issues) and report.codes() == {"timestamp_grid"}
    else:
        verify_passed = report.ok
    scenario["verify"] = report.to_dict()
    scenario["verify_passed"] = verify_passed
    scenario["passed"] = bool(scenario["passed"]) and verify_passed
    return scenario


def _run_all(base: Path) -> list[dict[str, Any]]:
    runners = (
        _run_c1_camera_drop,
        _run_c2_slow_disk_backpressure,
        _run_c3_writer_sigkill_recovery,
        _run_c4_preflight_block,
        _run_c5_bad_episode_injection,
        _run_c6_discard_last_rollback,
    )
    return [_attach_verify(base, runner(base)) for runner in runners]


def verify_chaos_suite(work_root: Path | None = None) -> dict[str, Any]:
    """Run all 6 deterministic chaos fault-injection scenarios end-to-end."""
    t0 = time.perf_counter()
    if work_root is not None:
        base = Path(work_root)
        base.mkdir(parents=True, exist_ok=True)
        scenarios = _run_all(base)
    else:
        with tempfile.TemporaryDirectory(prefix="robocollect_chaos_") as tmp_dir:
            scenarios = _run_all(Path(tmp_dir))

    elapsed_s = round(time.perf_counter() - t0, 2)
    passed_count = sum(1 for s in scenarios if s["passed"])
    return {
        "passed": passed_count == len(scenarios),
        "passed_count": passed_count,
        "total_count": len(scenarios),
        "elapsed_s": elapsed_s,
        "scenarios": scenarios,
    }
