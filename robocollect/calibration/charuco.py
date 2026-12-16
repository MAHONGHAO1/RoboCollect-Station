"""OpenCV ChArUco board generator, intrinsics solver, and Eye-to-Hand / Eye-in-Hand AX=XB solver."""

from __future__ import annotations

import io
import math
from dataclasses import dataclass
from typing import Any

import numpy as np
from PIL import Image

from .schema import BoardSpec


@dataclass(frozen=True)
class CharucoDetection:
    """Detected ChArUco interior corners and marker summary for one RGB image."""

    detected: bool
    num_corners: int
    num_markers: int
    corners_2d: np.ndarray
    corner_ids: np.ndarray


def _build_cv2_board(cv2: Any, spec: BoardSpec) -> Any:
    dict_id = getattr(cv2.aruco, spec.dictionary, cv2.aruco.DICT_4X4_50)
    aruco_dict = cv2.aruco.getPredefinedDictionary(dict_id)
    return cv2.aruco.CharucoBoard(
        (spec.squares_x, spec.squares_y),
        float(spec.square_length_m),
        float(spec.marker_length_m),
        aruco_dict,
    )


def generate_charuco_board_image(
    spec: BoardSpec | None = None,
    *,
    width_px: int = 600,
    height_px: int = 840,
    margin_px: int = 24,
) -> np.ndarray:
    """Render a crisp printable grayscale-to-RGB ChArUco board image."""
    import cv2

    cfg = spec or BoardSpec()
    board = _build_cv2_board(cv2, cfg)
    gray = board.generateImage((int(width_px), int(height_px)), marginSize=int(margin_px))
    return np.asarray(cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB), dtype=np.uint8)


def generate_charuco_board_png(
    spec: BoardSpec | None = None, *, width_px: int = 800, height_px: int = 1120
) -> bytes:
    """Return downloadable PNG bytes for printing a standard ChArUco target."""
    rgb = generate_charuco_board_image(spec, width_px=width_px, height_px=height_px)
    buf = io.BytesIO()
    Image.fromarray(rgb).save(buf, format="PNG")
    return buf.getvalue()


def detect_charuco_corners(
    rgb_image: np.ndarray, spec: BoardSpec | None = None
) -> CharucoDetection:
    """Detect ChArUco corners in an RGB image via OpenCV CharucoDetector."""
    import cv2

    cfg = spec or BoardSpec()
    board = _build_cv2_board(cv2, cfg)
    gray = cv2.cvtColor(rgb_image, cv2.COLOR_RGB2GRAY) if rgb_image.ndim == 3 else rgb_image
    detector = cv2.aruco.CharucoDetector(board)
    c_corners, c_ids, _m_corners, m_ids = detector.detectBoard(gray)
    n_markers = 0 if m_ids is None else int(len(m_ids))
    if c_corners is None or c_ids is None or len(c_ids) < 4:
        return CharucoDetection(
            detected=False,
            num_corners=0 if c_ids is None else int(len(c_ids)),
            num_markers=n_markers,
            corners_2d=np.zeros((0, 1, 2), dtype=np.float32),
            corner_ids=np.zeros((0, 1), dtype=np.int32),
        )
    return CharucoDetection(
        detected=True,
        num_corners=int(len(c_ids)),
        num_markers=n_markers,
        corners_2d=np.asarray(c_corners, dtype=np.float32),
        corner_ids=np.asarray(c_ids, dtype=np.int32),
    )


def _rvec_tvec_to_4x4(cv2: Any, rvec: np.ndarray, tvec: np.ndarray) -> np.ndarray:
    rot, _ = cv2.Rodrigues(rvec)
    mat = np.eye(4, dtype=np.float64)
    mat[:3, :3] = rot
    mat[:3, 3] = np.asarray(tvec, dtype=np.float64).reshape(3)
    return mat


def calibrate_intrinsics(
    rgb_images: list[np.ndarray], spec: BoardSpec | None = None
) -> dict[str, Any]:
    """Estimate pinhole intrinsics K, distortion D, RMS reprojection error, and board poses."""
    import cv2

    cfg = spec or BoardSpec()
    board = _build_cv2_board(cv2, cfg)
    obj_pts_list: list[np.ndarray] = []
    img_pts_list: list[np.ndarray] = []
    img_size: tuple[int, int] | None = None

    for rgb in rgb_images:
        h, w = int(rgb.shape[0]), int(rgb.shape[1])
        img_size = (w, h)
        det = detect_charuco_corners(rgb, cfg)
        if not det.detected or det.num_corners < 6:
            continue
        obj_p, img_p = board.matchImagePoints(det.corners_2d, det.corner_ids)
        if obj_p is not None and len(obj_p) >= 6:
            obj_pts_list.append(np.asarray(obj_p, dtype=np.float32))
            img_pts_list.append(np.asarray(img_p, dtype=np.float32))

    if img_size is None or len(obj_pts_list) < 3:
        raise ValueError(f"Need >=3 valid ChArUco views (detected {len(obj_pts_list)})")

    rms, k_mat, dist, rvecs, tvecs = cv2.calibrateCamera(
        obj_pts_list, img_pts_list, img_size, None, None
    )
    poses = [
        _rvec_tvec_to_4x4(cv2, rv, tv) for rv, tv in zip(rvecs, tvecs, strict=True)
    ]
    return {
        "intrinsics_k": np.asarray(k_mat, dtype=np.float64),
        "dist_coeffs": np.asarray(dist, dtype=np.float64).reshape(-1)[:5],
        "reprojection_error_px": float(rms),
        "valid_views": len(obj_pts_list),
        "t_cam_board_list": poses,
        "width": img_size[0],
        "height": img_size[1],
    }


def solve_eye_to_hand_single_board(
    rgb_image: np.ndarray,
    k_mat: np.ndarray,
    dist_coeffs: np.ndarray,
    *,
    spec: BoardSpec | None = None,
    t_base_board: np.ndarray | None = None,
) -> dict[str, Any]:
    """Solve Eye-to-Hand T_base_cam from a board placed at known pose T_base_board."""
    import cv2

    cfg = spec or BoardSpec()
    board = _build_cv2_board(cv2, cfg)
    det = detect_charuco_corners(rgb_image, cfg)
    if not det.detected or det.num_corners < 6:
        raise ValueError(f"Insufficient ChArUco corners detected ({det.num_corners} < 6)")
    obj_p, img_p = board.matchImagePoints(det.corners_2d, det.corner_ids)
    ok, rvec, tvec = cv2.solvePnP(obj_p, img_p, k_mat, dist_coeffs)
    if not ok:
        raise RuntimeError("cv2.solvePnP failed to converge on ChArUco board")
    proj, _ = cv2.projectPoints(obj_p, rvec, tvec, k_mat, dist_coeffs)
    err = np.linalg.norm(proj.reshape(-1, 2) - img_p.reshape(-1, 2), axis=1)
    rms_px = float(np.sqrt(np.mean(err**2)))
    t_cam_board = _rvec_tvec_to_4x4(cv2, rvec, tvec)
    base_board = np.eye(4, dtype=np.float64) if t_base_board is None else t_base_board
    t_base_cam = base_board @ np.linalg.inv(t_cam_board)
    return {
        "t_base_cam": t_base_cam,
        "t_cam_board": t_cam_board,
        "reprojection_error_px": rms_px,
        "num_corners": det.num_corners,
    }


def solve_hand_eye_ax_xb(
    t_base_ee_list: list[np.ndarray],
    t_cam_board_list: list[np.ndarray],
    *,
    mount_type: str = "eye_in_hand",
) -> np.ndarray:
    """Solve Eye-in-Hand (T_ee_cam) or Eye-to-Hand (T_base_cam) via OpenCV AX=XB."""
    import cv2

    if len(t_base_ee_list) < 4 or len(t_base_ee_list) != len(t_cam_board_list):
        raise ValueError("Hand-eye AX=XB requires >=4 paired robot & board poses")

    r_gripper: list[np.ndarray] = []
    t_gripper: list[np.ndarray] = []
    r_target: list[np.ndarray] = []
    t_target: list[np.ndarray] = []

    for t_be, t_cb in zip(t_base_ee_list, t_cam_board_list, strict=True):
        mat_be = np.asarray(t_be, dtype=np.float64)
        mat_g = np.linalg.inv(mat_be) if mount_type == "eye_to_hand" else mat_be
        mat_cb = np.asarray(t_cb, dtype=np.float64)
        r_gripper.append(mat_g[:3, :3])
        t_gripper.append(mat_g[:3, 3].reshape(3, 1))
        r_target.append(mat_cb[:3, :3])
        t_target.append(mat_cb[:3, 3].reshape(3, 1))

    r_out, t_out = cv2.calibrateHandEye(
        r_gripper, t_gripper, r_target, t_target, method=cv2.CALIB_HAND_EYE_PARK
    )
    res = np.eye(4, dtype=np.float64)
    res[:3, :3] = np.asarray(r_out, dtype=np.float64)
    res[:3, 3] = np.asarray(t_out, dtype=np.float64).reshape(3)
    return res


def transform_error_mm_deg(t_est: np.ndarray, t_truth: np.ndarray) -> tuple[float, float]:
    """Return (translation_error_mm, rotation_error_deg) between two 4x4 SE(3) transforms."""
    est = np.asarray(t_est, dtype=np.float64)
    tru = np.asarray(t_truth, dtype=np.float64)
    trans_mm = float(np.linalg.norm(est[:3, 3] - tru[:3, 3]) * 1000.0)
    r_err = est[:3, :3].T @ tru[:3, :3]
    cos_val = max(-1.0, min(1.0, (float(np.trace(r_err)) - 1.0) * 0.5))
    rot_deg = float(math.degrees(math.acos(cos_val)))
    return round(trans_mm, 3), round(rot_deg, 3)
