"""Camera intrinsics/extrinsics schema v1, geometric validator, and station profile store."""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np


@dataclass(frozen=True)
class BoardSpec:
    """Standard printable ChArUco calibration target geometry."""

    squares_x: int = 5
    squares_y: int = 7
    square_length_m: float = 0.032
    marker_length_m: float = 0.024
    dictionary: str = "DICT_4X4_50"

    def to_dict(self) -> dict[str, Any]:
        return {
            "squares_x": self.squares_x,
            "squares_y": self.squares_y,
            "square_length_m": self.square_length_m,
            "marker_length_m": self.marker_length_m,
            "dictionary": self.dictionary,
        }


@dataclass(frozen=True)
class CameraCalibration:
    """Single camera pinhole intrinsics, distortion, and 4x4 OpenCV-frame rigid extrinsics."""

    camera_key: str
    mount_type: str  # "eye_to_hand" | "eye_in_hand"
    parent_frame: str  # "base" | "ee" | "left_ee" | "right_ee"
    width: int
    height: int
    intrinsics_k: list[list[float]]
    distortion_model: str
    dist_coeffs: list[float]
    extrinsics_4x4: list[list[float]]
    reprojection_error_px: float = 0.0
    fovy_deg: float = 45.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "mount_type": self.mount_type,
            "parent_frame": self.parent_frame,
            "width": int(self.width),
            "height": int(self.height),
            "intrinsics_k": [[round(float(v), 6) for v in row] for row in self.intrinsics_k],
            "distortion_model": self.distortion_model,
            "dist_coeffs": [round(float(v), 6) for v in self.dist_coeffs],
            "extrinsics_4x4": [[round(float(v), 6) for v in row] for row in self.extrinsics_4x4],
            "reprojection_error_px": round(float(self.reprojection_error_px), 4),
            "fovy_deg": round(float(self.fovy_deg), 3),
        }


@dataclass(frozen=True)
class StationCalibration:
    """Complete station calibration record serialized to meta/calibration.json."""

    source: str
    robot_type: str
    cameras: dict[str, CameraCalibration]
    calibrated_at_iso: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    board_spec: BoardSpec | None = None
    schema_version: int = 1

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "schema_version": self.schema_version,
            "source": self.source,
            "robot_type": self.robot_type,
            "calibrated_at_iso": self.calibrated_at_iso,
            "cameras": {k: v.to_dict() for k, v in self.cameras.items()},
        }
        if self.board_spec is not None:
            out["board_spec"] = self.board_spec.to_dict()
        return out


def _validate_single_camera(
    cam_key: str, spec: dict[str, Any], max_reproj_px: float
) -> list[str]:
    issues: list[str] = []
    k_mat = np.asarray(spec.get("intrinsics_k", []), dtype=np.float64)
    if k_mat.shape != (3, 3) or not np.all(np.isfinite(k_mat)):
        return [f"{cam_key}: invalid 3x3 intrinsics_k"]
    if k_mat[0, 0] <= 0.0 or k_mat[1, 1] <= 0.0:
        issues.append(f"{cam_key}: focal lengths fx/fy must be positive")
    t_mat = np.asarray(spec.get("extrinsics_4x4", []), dtype=np.float64)
    if t_mat.shape != (4, 4) or not np.all(np.isfinite(t_mat)):
        return [*issues, f"{cam_key}: invalid 4x4 extrinsics_4x4"]
    rot = t_mat[:3, :3]
    ortho_err = float(np.max(np.abs(rot.T @ rot - np.eye(3))))
    det = float(np.linalg.det(rot))
    if ortho_err > 1e-2 or not math.isclose(det, 1.0, abs_tol=2e-2):
        issues.append(f"{cam_key}: extrinsics rotation not SO(3) (ortho={ortho_err:.4f})")
    reproj = float(spec.get("reprojection_error_px", 0.0))
    if reproj > max_reproj_px:
        issues.append(f"{cam_key}: reprojection {reproj:.3f}px > {max_reproj_px:.2f}px")
    return issues


def validate_calibration(
    cal_dict: dict[str, Any] | None,
    *,
    expected_cameras: tuple[str, ...] = (),
    max_reproj_px: float = 1.5,
) -> dict[str, Any]:
    """Validate station calibration schema, SO(3) extrinsics, coverage, and reprojection error."""
    if not isinstance(cal_dict, dict):
        return {"valid": False, "calibrated": False, "issues": ["missing calibration payload"]}
    source = str(cal_dict.get("source", "uncalibrated"))
    cams = cal_dict.get("cameras")
    if source == "uncalibrated" or not isinstance(cams, dict) or not cams:
        return {"valid": False, "calibrated": False, "source": source, "issues": ["uncalibrated"]}
    issues: list[str] = []
    max_reproj = 0.0
    for cam_key, spec in cams.items():
        if not isinstance(spec, dict):
            issues.append(f"{cam_key}: malformed camera calibration")
            continue
        issues.extend(_validate_single_camera(cam_key, spec, max_reproj_px))
        max_reproj = max(max_reproj, float(spec.get("reprojection_error_px", 0.0)))
    missing = [c for c in expected_cameras if c not in cams]
    if missing:
        issues.append(f"missing camera calibrations: {', '.join(missing)}")
    return {
        "valid": len(issues) == 0,
        "calibrated": True,
        "source": source,
        "camera_count": len(cams),
        "max_reprojection_error_px": round(max_reproj, 4),
        "issues": issues,
    }


def _calib_store_dir() -> Path:
    override = os.environ.get("ROBOCOLLECT_CALIB_DIR", "").strip()
    if override:
        return Path(override)
    return Path.home() / ".robocollect" / "calibrations"


def _safe_key(station_key: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", station_key).strip("_") or "default"


def save_station_calibration(station_key: str, cal_dict: dict[str, Any]) -> Path:
    """Persist reusable station calibration profile so fixed rigs calibrate once."""
    root = _calib_store_dir()
    root.mkdir(parents=True, exist_ok=True)
    target = root / f"{_safe_key(station_key)}.json"
    tmp = target.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cal_dict, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(target)
    return target


def load_station_calibration(station_key: str) -> dict[str, Any] | None:
    """Load saved per-station calibration profile if present and readable."""
    target = _calib_store_dir() / f"{_safe_key(station_key)}.json"
    if not target.is_file():
        return None
    try:
        parsed = json.loads(target.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except (OSError, json.JSONDecodeError):
        return None
