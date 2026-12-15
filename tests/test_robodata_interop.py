"""Cross-repository integration test validating RoboCollect output directly with RoboData Workbench."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import time

import pytest

from robocollect.engine.capture_loop import EdgeSessionController

_LOCAL_ROBODATA_EXE = Path(
    r"C:\Users\EDY\Desktop\workspace\Project_047_双平台本地部署与演示验收\tmp\repos\embodied\.venv\Scripts\robodata.exe"
)


def _find_robodata_cli() -> str | None:
    if _LOCAL_ROBODATA_EXE.is_file():
        return str(_LOCAL_ROBODATA_EXE)
    return shutil.which("robodata")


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
    robodata_exe = _find_robodata_cli()
    if not robodata_exe:
        pytest.skip("robodata-workbench CLI not installed in this environment")

    # 1) Normal clean recording must pass LeRobotV21Adapter + 100% of RoboData quality checks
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

    # 2) Intentional C5 bad episode must be caught by RoboData's timestamp_interval & signal_step_spike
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
    issues = [
        issue
        for ep in bad_payload.get("episodes", [])
        for issue in ep.get("issues", [])
    ]
    triggered = {issue.get("rule") for issue in issues}
    assert "timestamp_interval" in triggered
    assert "signal_step_spike" in triggered
