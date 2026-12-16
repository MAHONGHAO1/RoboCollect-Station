"""Spatial camera intrinsics, hand-eye (AX=XB) calibration, and MuJoCo ground-truth verification."""

from __future__ import annotations

from .charuco import (
    CharucoDetection,
    calibrate_intrinsics,
    detect_charuco_corners,
    generate_charuco_board_image,
    generate_charuco_board_png,
    solve_eye_to_hand_single_board,
    solve_hand_eye_ax_xb,
    transform_error_mm_deg,
)
from .mujoco_truth import (
    build_synthetic_calibration,
    extract_mujoco_calibration,
    run_virtual_charuco_verification,
)
from .schema import (
    BoardSpec,
    CameraCalibration,
    StationCalibration,
    load_station_calibration,
    save_station_calibration,
    validate_calibration,
)

__all__ = [
    "BoardSpec",
    "CameraCalibration",
    "CharucoDetection",
    "StationCalibration",
    "build_synthetic_calibration",
    "calibrate_intrinsics",
    "detect_charuco_corners",
    "extract_mujoco_calibration",
    "generate_charuco_board_image",
    "generate_charuco_board_png",
    "load_station_calibration",
    "run_virtual_charuco_verification",
    "save_station_calibration",
    "solve_eye_to_hand_single_board",
    "solve_hand_eye_ax_xb",
    "transform_error_mm_deg",
    "validate_calibration",
]
