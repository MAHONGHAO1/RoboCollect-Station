"""Tests for ChArUco intrinsics, Eye-to-Hand & Eye-in-Hand AX=XB, and MuJoCo ground-truth calib."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from robocollect.adapters.mujoco_arms import (
    SUPPORTED_ROBOTS,
    MuJoCoArmAdapter,
    mujoco_extra_installed,
)
from robocollect.calibration import (
    BoardSpec,
    calibrate_intrinsics,
    detect_charuco_corners,
    generate_charuco_board_image,
    generate_charuco_board_png,
    load_station_calibration,
    run_virtual_charuco_verification,
    save_station_calibration,
    solve_eye_to_hand_single_board,
    solve_hand_eye_ax_xb,
    transform_error_mm_deg,
    validate_calibration,
)
from robocollect.calibration.mujoco_truth import (
    _look_at_cv,
    _pinhole_k,
    _pose_4x4,
    _render_projected_board,
)


def test_charuco_board_generation_detection_and_intrinsics() -> None:
    spec = BoardSpec()
    png = generate_charuco_board_png(spec, width_px=500, height_px=700)
    assert png.startswith(b"\x89PNG")

    px_per_m = 2500.0
    margin_m = 0.012
    bw_px = int(round(spec.squares_x * spec.square_length_m * px_per_m))
    bh_px = int(round(spec.squares_y * spec.square_length_m * px_per_m))
    m_px = int(round(margin_m * px_per_m))
    board_rgb = generate_charuco_board_image(
        spec, width_px=bw_px + 2 * m_px, height_px=bh_px + 2 * m_px, margin_px=m_px
    )
    det = detect_charuco_corners(board_rgb, spec)
    assert det.detected is True
    assert det.num_corners == 24

    # Render 5 diverse views and verify calibrate_intrinsics recovers focal length cleanly
    w, h = 640, 480
    k_true = _pinhole_k(w, h, 48.0)
    t_base_board = _pose_4x4(np.diag([1.0, -1.0, -1.0]), np.array([0.32, 0.11, 0.005]))
    center = (t_base_board @ np.array([0.08, 0.112, 0.0, 1.0]))[:3]
    eyes = [
        (np.array([0.36, -0.22, 0.44]), np.array([0.1, 0.95, 0.0])),
        (np.array([0.56, -0.16, 0.48]), np.array([-0.2, 0.9, 0.1])),
        (np.array([0.24, 0.18, 0.43]), np.array([0.3, 0.8, 0.2])),
        (np.array([0.58, 0.20, 0.45]), np.array([-0.4, 0.7, 0.1])),
        (np.array([0.40, 0.02, 0.50]), np.array([0.85, 0.4, 0.0])),
    ]
    views = []
    for eye, up in eyes:
        t_bc = _look_at_cv(eye, center, up)
        t_cb = np.linalg.inv(t_bc) @ t_base_board
        views.append(_render_projected_board(board_rgb, spec, k_true, t_cb, w, h, margin_m=margin_m))
    cal = calibrate_intrinsics(views, spec)
    assert cal["valid_views"] == 5
    assert cal["reprojection_error_px"] < 0.5
    assert abs(float(cal["intrinsics_k"][0, 0]) - float(k_true[0, 0])) / float(k_true[0, 0]) < 0.05


def test_virtual_charuco_eye_to_hand_and_eye_in_hand_ax_xb_accuracy() -> None:
    res = run_virtual_charuco_verification(robot_id="franka_panda")
    assert res["passed"] is True, res
    assert res["eye_to_hand"]["translation_error_mm"] < 2.0
    assert res["eye_to_hand"]["rotation_error_deg"] < 0.5
    assert res["eye_in_hand_ax_xb"]["translation_error_mm"] < 2.0
    assert res["eye_in_hand_ax_xb"]["rotation_error_deg"] < 0.5
    # Verify eye_to_hand AX=XB branch too using synthetic paired poses
    t_be = [_pose_4x4(np.eye(3), np.array([0.1 * i, 0.05 * i, 0.3])) for i in range(4)]
    err_mm, err_deg = transform_error_mm_deg(t_be[0], t_be[0])
    assert err_mm == 0.0 and err_deg == 0.0
    with pytest.raises(ValueError):
        solve_hand_eye_ax_xb(t_be[:2], t_be[:2])
    with pytest.raises(ValueError):
        solve_eye_to_hand_single_board(np.zeros((120, 160, 3), dtype=np.uint8), np.eye(3), np.zeros(5))


def test_calibration_schema_validation_and_station_persistence(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.setenv("ROBOCOLLECT_CALIB_DIR", str(tmp_path))
    assert validate_calibration(None)["valid"] is False
    assert validate_calibration({"source": "uncalibrated", "cameras": {}})["calibrated"] is False

    bad_cal = {
        "schema_version": 1,
        "source": "charuco_opencv",
        "robot_type": "webcam_proxy_6dof",
        "cameras": {
            "observation.images.cam_webcam": {
                "intrinsics_k": [[500, 0, 320], [0, 500, 240], [0, 0, 1]],
                "extrinsics_4x4": [[2, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
                "reprojection_error_px": 2.4,
            }
        },
    }
    bad_res = validate_calibration(bad_cal, max_reproj_px=1.5)
    assert bad_res["valid"] is False
    assert len(bad_res["issues"]) >= 2

    good_cal = {
        "schema_version": 1,
        "source": "charuco_opencv",
        "robot_type": "webcam_proxy_6dof",
        "cameras": {
            "observation.images.cam_webcam": {
                "mount_type": "eye_to_hand",
                "parent_frame": "base",
                "width": 640,
                "height": 480,
                "intrinsics_k": [[500.0, 0.0, 320.0], [0.0, 500.0, 240.0], [0.0, 0.0, 1.0]],
                "distortion_model": "plumb_bob",
                "dist_coeffs": [0.0, 0.0, 0.0, 0.0, 0.0],
                "extrinsics_4x4": np.eye(4).tolist(),
                "reprojection_error_px": 0.25,
                "fovy_deg": 48.0,
            }
        },
    }
    saved_path = save_station_calibration("webcam_0", good_cal)
    assert saved_path.is_file()
    loaded = load_station_calibration("webcam_0")
    assert loaded is not None
    assert validate_calibration(loaded, expected_cameras=("observation.images.cam_webcam",))["valid"]


@pytest.mark.skipif(not mujoco_extra_installed(), reason="mujoco extra not installed")
@pytest.mark.parametrize("robot_id", SUPPORTED_ROBOTS)
def test_mujoco_arm_ground_truth_calibration_valid_for_all_robots(
    robot_id: str, monkeypatch: Any
) -> None:
    monkeypatch.setenv("ROBOCOLLECT_OFFLINE_SIM", "1")
    adapter = MuJoCoArmAdapter(robot_id=robot_id, fps=20, width=160, height=120)
    try:
        adapter.open()
        cal = adapter.get_calibration()
        expected = tuple(c.key for c in adapter.info().cameras)
        check = validate_calibration(cal, expected_cameras=expected, max_reproj_px=0.01)
        assert check["valid"] is True, check
        assert cal["source"] == "mujoco_ground_truth"
        # Verify wrist cameras are eye_in_hand and front/high cameras are eye_to_hand
        for k, spec in cal["cameras"].items():
            if "wrist" in k:
                assert spec["mount_type"] == "eye_in_hand"
            else:
                assert spec["mount_type"] == "eye_to_hand"
                assert math.isfinite(spec["intrinsics_k"][0][0])
    finally:
        adapter.close()


def test_preflight_8_point_strict_vs_warn_and_calibration_api(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from robocollect.adapters.synthetic import SyntheticRigAdapter
    from robocollect.preflight import run_preflight
    from robocollect.web.app import create_app

    class _UncalibratedAdapter(SyntheticRigAdapter):
        def get_calibration(self) -> dict[str, Any]:
            return {"schema_version": 1, "source": "uncalibrated", "cameras": {}}

        def get_sync_status(self) -> dict[str, Any]:
            return {
                "sync_mode": "approx_time_sync",
                "reference_clock": "perf_counter_ns",
                "max_skew_ms": 15.0,
                "last_skew_ms": 28.0,
                "stale_streams": [],
            }

    adp = _UncalibratedAdapter(fps=30, width=160, height=120)
    try:
        soft = run_preflight(adp, output_dir=tmp_path, strict_calib_sync=False)
        assert soft.passed is True
        assert len(soft.checks) == 8
        hard = run_preflight(adp, output_dir=tmp_path, strict_calib_sync=True)
        assert hard.passed is False
        failed = hard.to_dict()["failed_ids"]
        assert "time_sync_health" in failed
        assert "spatial_calibration_ready" in failed
    finally:
        adp.close()

    app = create_app(output_dir=tmp_path / "web_cal", adapter_id="synthetic", fps=30, width=160, height=120)
    with TestClient(app) as client:
        r_cal = client.get("/api/calibration")
        assert r_cal.status_code == 200
        assert r_cal.json()["validation"]["valid"] is True

        r_png = client.get("/api/calibration/board.png")
        assert r_png.status_code == 200
        assert r_png.content.startswith(b"\x89PNG")

        r_ver = client.post("/api/calibration/verify-sim")
        assert r_ver.status_code == 200
        assert r_ver.json()["passed"] is True

        r_det = client.post("/api/calibration/detect-frame")
        assert r_det.status_code == 200
        assert "cameras" in r_det.json()

        r_bad = client.post("/api/calibration/save", json={"station_key": "t", "calibration": {}})
        assert r_bad.status_code == 422

        r_cfg = client.post("/api/config", json={"strict_calib_sync": True})
        assert r_cfg.status_code == 200
        assert r_cfg.json()["strict_calib_sync"] is True
