"""Cross-repository integration tests validating RoboCollect output with RoboData Workbench."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

import pytest

from robocollect.adapters.registry import sim_extra_installed
from robocollect.cli import resolve_robodata_cli
from robocollect.engine.session import EdgeSessionController


def _run_robodata(exe: str, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [exe, *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def test_robodata_accepts_clean_episode_and_catches_c5_fault(tmp_path: Path) -> None:
    robodata_exe = resolve_robodata_cli()
    if not robodata_exe:
        pytest.skip("robodata-workbench CLI not installed (set ROBOCOLLECT_ROBODATA_BIN or PATH)")

    clean_dir = tmp_path / "clean_session"
    ctrl = EdgeSessionController(output_dir=clean_dir, fps=30, width=320, height=240)
    try:
        assert ctrl.run_preflight().passed is True
        ctrl.start_recording(task_prompt="clean_robodata_handoff")
        time.sleep(1.1)
        res = ctrl.stop_recording()
        assert res["ok"] is True
    finally:
        ctrl.shutdown()

    det_proc = _run_robodata(robodata_exe, ["adapters", "detect", "--input", str(clean_dir)])
    assert det_proc.returncode == 0, det_proc.stdout + det_proc.stderr
    assert "lerobot_v21" in det_proc.stdout.lower()

    clean_out_dir = tmp_path / "clean_report"
    chk_clean = _run_robodata(
        robodata_exe,
        [
            "check",
            "--data-root",
            str(clean_dir),
            "--output",
            str(clean_out_dir),
            "--fail-on-incomplete",
        ],
    )
    assert chk_clean.returncode == 0, chk_clean.stdout + chk_clean.stderr
    clean_payload = json.loads((clean_out_dir / "quality_report.json").read_text(encoding="utf-8"))
    assert clean_payload["episodes"][0]["status"] == "passed"
    assert clean_payload["episodes"][0]["issues"] == []

    bad_dir = tmp_path / "bad_c5_session"
    ctrl_bad = EdgeSessionController(output_dir=bad_dir, fps=30, width=320, height=240)
    try:
        assert ctrl_bad.run_preflight().passed is True
        ctrl_bad.update_chaos({"c5_timestamp_spike": True})
        ctrl_bad.start_recording(task_prompt="bad_c5_robodata_demo")
        time.sleep(1.1)
        res_bad = ctrl_bad.stop_recording()
        assert res_bad["ok"] is True
    finally:
        ctrl_bad.shutdown()

    bad_out_dir = tmp_path / "bad_report"
    chk_bad = _run_robodata(
        robodata_exe,
        ["check", "--data-root", str(bad_dir), "--output", str(bad_out_dir)],
    )
    assert chk_bad.returncode != 0, "Expected RoboData to flag C5 bad episode"
    bad_payload = json.loads((bad_out_dir / "quality_report.json").read_text(encoding="utf-8"))
    triggered = {
        issue.get("rule")
        for ep in bad_payload.get("episodes", [])
        for issue in ep.get("issues", [])
    }
    assert "timestamp_interval" in triggered
    assert "signal_step_spike" in triggered


@pytest.mark.parametrize("env_id", ["Reacher-v5", "Pusher-v5"])
def test_robodata_accepts_real_mujoco_episode(tmp_path: Path, env_id: str) -> None:
    if not sim_extra_installed():
        pytest.skip("Optional [sim] extra (gymnasium + mujoco) not installed")
    robodata_exe = resolve_robodata_cli()
    if not robodata_exe:
        pytest.skip("robodata-workbench CLI not installed (set ROBOCOLLECT_ROBODATA_BIN or PATH)")

    ds_dir = tmp_path / f"mujoco_{env_id}"
    ctrl = EdgeSessionController(
        output_dir=ds_dir,
        adapter_id="gymnasium_sim",
        fps=30,
        width=320,
        height=240,
        adapter_options={"env_id": env_id},
    )
    try:
        assert ctrl.run_preflight().passed is True
        ctrl.send_control_input({"dx": 0.6, "dy": -0.3})
        ctrl.start_recording(task_prompt=f"mujoco_{env_id}_demo")
        time.sleep(1.2)
        res = ctrl.stop_recording()
        assert res["ok"] is True
        assert int(res["frames_written"]) >= 18
    finally:
        ctrl.shutdown()

    out_dir = tmp_path / f"report_{env_id}"
    chk = _run_robodata(
        robodata_exe,
        [
            "check",
            "--data-root",
            str(ds_dir),
            "--output",
            str(out_dir),
            "--fail-on-incomplete",
        ],
    )
    assert chk.returncode == 0, chk.stdout + chk.stderr
    payload = json.loads((out_dir / "quality_report.json").read_text(encoding="utf-8"))
    assert payload["episodes"][0]["status"] == "passed"
    assert payload["episodes"][0]["issues"] == []
