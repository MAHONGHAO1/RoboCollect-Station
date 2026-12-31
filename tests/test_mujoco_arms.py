"""Tests for MuJoCo 3-robot multi-camera arm adapter (Panda, SO-ARM100, ALOHA) & IK teleop."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from robocollect.adapters.mujoco_arms import (
    ROBOT_PROFILES,
    SUPPORTED_ROBOTS,
    MuJoCoArmAdapter,
    mujoco_extra_installed,
)
from robocollect.adapters.mujoco_arms.procedural_mjcf import build_procedural_xml
from robocollect.engine.session import EdgeSessionController


def test_procedural_mjcf_and_profiles_cover_three_robots() -> None:
    """All three flagship robots define consistent joint/camera metadata and offline XML."""
    import numpy as np

    from robocollect.adapters.mujoco_arms.ik_controller import TeleopController
    from robocollect.adapters.mujoco_arms.scene_builder import _lookat_xyaxes

    assert SUPPORTED_ROBOTS == ("franka_panda", "so_arm100", "aloha_bimanual")
    axes = _lookat_xyaxes((1.0, -0.5, 0.8), (0.3, 0.0, 0.2))
    assert len(axes) == 6
    for rid in SUPPORTED_ROBOTS:
        prof = ROBOT_PROFILES[rid]
        xml = build_procedural_xml(prof)
        assert "<mujoco" in xml and "rc_cube" in xml and "rc_tray" in xml
        assert len(prof.camera_map) >= 2
        assert len(prof.joint_names) >= 6

        ctrl = TeleopController(prof)
        cube = np.asarray(prof.cube_start, dtype=np.float64)
        phases = set()
        for t in (0.4, 1.8, 2.6, 3.4, 4.4, 5.6, 6.6, 7.8, 8.6):
            tgts = ctrl.compute_targets(t, cube)
            for tgt in tgts.values():
                phases.add(tgt.phase)
        assert len(phases) >= 4
        ctrl.apply_command({"dx": 0.5, "dy": -0.3, "dz": 0.2, "gripper": 0.1})
        assert ctrl.mode == "teleop"
        ctrl.apply_command({"mode": "expert", "reset": True})
        assert ctrl.mode == "expert"
        assert ctrl.consume_reset() is True


@pytest.mark.skipif(not mujoco_extra_installed(), reason="mujoco extra not installed")
@pytest.mark.parametrize("robot_id", SUPPORTED_ROBOTS)
def test_mujoco_arm_offline_procedural_step_and_teleop(
    robot_id: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Offline procedural fallback renders all cameras and tracks live 3D IK targets."""
    monkeypatch.setenv("ROBOCOLLECT_OFFLINE_SIM", "1")
    adapter = MuJoCoArmAdapter(robot_id=robot_id, fps=30, width=160, height=120)
    try:
        probe = adapter.probe()
        assert probe["ok"] is True
        assert probe["asset_source"] == "procedural_mjcf"
        info = adapter.info()
        assert info.active_env == robot_id
        assert len(info.cameras) == len(ROBOT_PROFILES[robot_id].camera_map)

        step_expert = adapter.read_step(1, 0.5)
        assert step_expert.extras["robot_profile"] == robot_id
        assert step_expert.extras["control_mode"] == "expert"
        assert set(step_expert.images.keys()) == {c.key for c in info.cameras}
        for frame in step_expert.images.values():
            assert frame.shape == (120, 160, 3)

        # Switch to live 3D IK teleop mode and command absolute target + gripper close
        ws_min = ROBOT_PROFILES[robot_id].workspace_min
        ws_max = ROBOT_PROFILES[robot_id].workspace_max
        mid = [(a + b) * 0.5 for a, b in zip(ws_min, ws_max, strict=True)]
        adapter.set_control_input(
            {"target_x": mid[0], "target_y": mid[1], "target_z": mid[2], "gripper": 0.2}
        )
        step_teleop = adapter.read_step(2, 0.55)
        assert step_teleop.extras["control_mode"] == "teleop"
        assert step_teleop.extras["phase"] == "teleop"
        assert abs(step_teleop.extras["gripper"] - 0.2) < 1e-3

        # Delta nudge and return to expert + reset
        adapter.set_control_input({"dx": 0.4, "dy": -0.3, "dz": 0.2})
        step_nudge = adapter.read_step(3, 0.6)
        assert step_nudge.extras["control_mode"] == "teleop"
        adapter.set_control_input({"mode": "expert", "reset": True})
        step_reset = adapter.read_step(4, 0.65)
        assert step_reset.extras["control_mode"] == "expert"

        # Verify CPU orthographic fallback renderer works if OpenGL FBO is unavailable
        from robocollect.adapters.mujoco_arms.scene_builder import render_headless_fallback

        assert adapter._handles is not None
        fb = render_headless_fallback(adapter._handles, 160, 120, 0)
        assert fb.shape == (120, 160, 3)
    finally:
        adapter.close()


@pytest.mark.skipif(not mujoco_extra_installed(), reason="mujoco extra not installed")
def test_mujoco_arm_full_session_lerobot_v21_recording(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Full EdgeSessionController preflight + isolated writer recording with Franka Panda."""
    monkeypatch.setenv("ROBOCOLLECT_OFFLINE_SIM", "1")
    out_dir = tmp_path / "panda_lerobot_session"
    ctrl = EdgeSessionController(
        output_dir=out_dir,
        adapter_id="mujoco_arm",
        fps=30,
        width=160,
        height=120,
        task_prompt="pick_cube_to_tray_panda",
        adapter_options={"env_id": "franka_panda"},
    )
    try:
        pf = ctrl.run_preflight()
        assert pf.passed, pf.to_dict()
        started = ctrl.start_recording()
        assert started["state"] == "RECORDING"
        time.sleep(0.9)
        stopped = ctrl.stop_recording()
        assert stopped["ok"] is True, stopped

        info = json.loads((out_dir / "meta" / "info.json").read_text(encoding="utf-8"))
        assert info["robot_type"] == "franka_panda"
        assert "observation.images.cam_front" in info["features"]
        assert "observation.images.cam_wrist" in info["features"]
        assert (out_dir / "data" / "chunk-000" / "episode_000000.parquet").is_file()
        assert (
            out_dir
            / "videos"
            / "chunk-000"
            / "observation.images.cam_front"
            / "episode_000000.mp4"
        ).is_file()
        assert (
            out_dir
            / "videos"
            / "chunk-000"
            / "observation.images.cam_wrist"
            / "episode_000000.mp4"
        ).is_file()

        snap = ctrl.snapshot()
        assert snap["scene_3d"]["robot_profile"] == "franka_panda"
        assert len(snap["episodes"]) == 1
    finally:
        ctrl.shutdown()
