"""MuJoCo ground-truth calibration extraction and virtual ChArUco self-verification."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from .charuco import (
    generate_charuco_board_image,
    solve_eye_to_hand_single_board,
    solve_hand_eye_ax_xb,
    transform_error_mm_deg,
)
from .schema import BoardSpec, CameraCalibration, StationCalibration

_GL_TO_CV = np.diag([1.0, -1.0, -1.0])


def _pinhole_k(width: int, height: int, fovy_deg: float) -> np.ndarray:
    fy = 0.5 * float(height) / math.tan(math.radians(float(fovy_deg)) * 0.5)
    return np.array(
        [[fy, 0.0, 0.5 * float(width)], [0.0, fy, 0.5 * float(height)], [0.0, 0.0, 1.0]],
        dtype=np.float64,
    )


def _pose_4x4(rot: np.ndarray, pos: np.ndarray) -> np.ndarray:
    mat = np.eye(4, dtype=np.float64)
    mat[:3, :3] = rot
    mat[:3, 3] = pos
    return mat


def extract_mujoco_calibration(
    mujoco: Any,
    model: Any,
    data: Any,
    *,
    robot_type: str,
    camera_map: tuple[tuple[str, str], ...],
    width: int,
    height: int,
    ee_site_ids: dict[str, int],
) -> StationCalibration:
    """Extract exact ground-truth intrinsics & OpenCV-frame extrinsics from MuJoCo."""
    cameras: dict[str, CameraCalibration] = {}
    for le_key, mj_cam in camera_map:
        cid = int(mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_CAMERA, mj_cam))
        if cid < 0:
            continue
        fovy = float(model.cam_fovy[cid])
        k_mat = _pinhole_k(width, height, fovy)
        r_world_gl = np.asarray(data.cam_xmat[cid], dtype=np.float64).reshape(3, 3)
        p_world = np.asarray(data.cam_xpos[cid], dtype=np.float64).reshape(3)
        t_base_cam = _pose_4x4(r_world_gl @ _GL_TO_CV, p_world)

        is_wrist = "wrist" in le_key
        if is_wrist and ee_site_ids:
            arm_key = "left" if "left" in le_key else ("right" if "right" in le_key else "arm")
            sid = ee_site_ids.get(arm_key, next(iter(ee_site_ids.values())))
            r_be = np.asarray(data.site_xmat[sid], dtype=np.float64).reshape(3, 3)
            p_be = np.asarray(data.site_xpos[sid], dtype=np.float64).reshape(3)
            t_base_ee = _pose_4x4(r_be, p_be)
            extrinsics = np.linalg.inv(t_base_ee) @ t_base_cam
            mount_type = "eye_in_hand"
            parent_frame = f"{arm_key}_ee" if arm_key in ("left", "right") else "ee"
        else:
            extrinsics = t_base_cam
            mount_type = "eye_to_hand"
            parent_frame = "base"

        cameras[le_key] = CameraCalibration(
            camera_key=le_key,
            mount_type=mount_type,
            parent_frame=parent_frame,
            width=width,
            height=height,
            intrinsics_k=k_mat.tolist(),
            distortion_model="plumb_bob",
            dist_coeffs=[0.0, 0.0, 0.0, 0.0, 0.0],
            extrinsics_4x4=extrinsics.tolist(),
            reprojection_error_px=0.0,
            fovy_deg=fovy,
        )
    return StationCalibration(
        source="mujoco_ground_truth",
        robot_type=robot_type,
        cameras=cameras,
        board_spec=BoardSpec(),
    )


def build_synthetic_calibration(
    *, robot_type: str, camera_specs: tuple[Any, ...]
) -> StationCalibration:
    """Return deterministic ground-truth calibration for the synthetic bimanual test rig."""
    cams: dict[str, CameraCalibration] = {}
    for idx, spec in enumerate(camera_specs):
        k_mat = _pinhole_k(spec.width, spec.height, 45.0)
        is_wrist = "wrist" in spec.key
        t_mat = np.eye(4, dtype=np.float64)
        if is_wrist:
            t_mat[:3, 3] = [0.05, 0.0, 0.02]
        else:
            t_mat[:3, :3] = np.array([[0.0, 1.0, 0.0], [0.5, 0.0, -0.866], [-0.866, 0.0, -0.5]])
            t_mat[:3, 3] = [0.85, -0.15 * idx, 0.65]
        cams[spec.key] = CameraCalibration(
            camera_key=spec.key,
            mount_type="eye_in_hand" if is_wrist else "eye_to_hand",
            parent_frame="ee" if is_wrist else "base",
            width=spec.width,
            height=spec.height,
            intrinsics_k=k_mat.tolist(),
            distortion_model="plumb_bob",
            dist_coeffs=[0.0, 0.0, 0.0, 0.0, 0.0],
            extrinsics_4x4=t_mat.tolist(),
            reprojection_error_px=0.0,
            fovy_deg=45.0,
        )
    return StationCalibration(
        source="synthetic_ground_truth",
        robot_type=robot_type,
        cameras=cams,
        board_spec=BoardSpec(),
    )


def _render_projected_board(
    board_rgb: np.ndarray,
    spec: BoardSpec,
    k_mat: np.ndarray,
    t_cam_board: np.ndarray,
    width: int,
    height: int,
    *,
    margin_m: float = 0.012,
) -> np.ndarray:
    """Project a physical ChArUco board (with white quiet-zone) via exact pinhole homography."""
    import cv2

    bw = spec.squares_x * spec.square_length_m
    bh = spec.squares_y * spec.square_length_m
    m = float(margin_m)
    obj_corners = np.array(
        [[-m, -m, 0.0], [bw + m, -m, 0.0], [bw + m, bh + m, 0.0], [-m, bh + m, 0.0]],
        dtype=np.float64,
    )
    rot_vec, _ = cv2.Rodrigues(t_cam_board[:3, :3])
    proj, _ = cv2.projectPoints(
        obj_corners, rot_vec, t_cam_board[:3, 3].reshape(3, 1), k_mat, np.zeros(5)
    )
    dst = proj.reshape(4, 2).astype(np.float32)
    h_b, w_b = board_rgb.shape[:2]
    src = np.array([[0, 0], [w_b - 1, 0], [w_b - 1, h_b - 1], [0, h_b - 1]], dtype=np.float32)
    hom = cv2.getPerspectiveTransform(src, dst)
    return np.asarray(
        cv2.warpPerspective(
            board_rgb, hom, (width, height),
            borderMode=cv2.BORDER_CONSTANT, borderValue=(22, 26, 34),
        ),
        dtype=np.uint8,
    )


def _look_at_cv(eye: np.ndarray, target: np.ndarray, up_hint: np.ndarray) -> np.ndarray:
    """Build 4x4 T_world_cam in OpenCV frame (+X right, +Y down, +Z forward toward target)."""
    z_axis = target - eye
    z_axis = z_axis / np.linalg.norm(z_axis)
    x_axis = np.cross(z_axis, up_hint)
    x_axis = x_axis / np.linalg.norm(x_axis)
    y_axis = np.cross(z_axis, x_axis)
    rot = np.column_stack([x_axis, y_axis, z_axis])
    return _pose_4x4(rot, eye)


def run_virtual_charuco_verification(*, robot_id: str = "franka_panda") -> dict[str, Any]:
    """Run full OpenCV ChArUco Eye-to-Hand & Eye-in-Hand AX=XB verification vs ground truth."""
    spec = BoardSpec()
    w, h = 640, 480
    k_mat = _pinhole_k(w, h, 48.0)
    dist = np.zeros(5, dtype=np.float64)
    px_per_m = 2500.0
    margin_m = 0.012
    bw_px = int(round(spec.squares_x * spec.square_length_m * px_per_m))
    bh_px = int(round(spec.squares_y * spec.square_length_m * px_per_m))
    m_px = int(round(margin_m * px_per_m))
    board_rgb = generate_charuco_board_image(
        spec, width_px=bw_px + 2 * m_px, height_px=bh_px + 2 * m_px, margin_px=m_px
    )
    # Face-up board on tabletop: board local +X right, +Y toward -world_Y, -Z toward +world_Z
    t_base_board = _pose_4x4(np.diag([1.0, -1.0, -1.0]), np.array([0.32, 0.11, 0.005]))
    half_w = 0.5 * spec.squares_x * spec.square_length_m
    half_h = 0.5 * spec.squares_y * spec.square_length_m
    board_center = (t_base_board @ np.array([half_w, half_h, 0.0, 1.0]))[:3]

    # 1) Eye-to-Hand (fixed front camera looking at tabletop ChArUco board)
    t_base_cam_true = _look_at_cv(
        np.array([0.58, -0.32, 0.44]), board_center, np.array([0.0, 0.0, 1.0])
    )
    t_cam_board_front = np.linalg.inv(t_base_cam_true) @ t_base_board
    img_front = _render_projected_board(
        board_rgb, spec, k_mat, t_cam_board_front, w, h, margin_m=margin_m
    )
    eth = solve_eye_to_hand_single_board(
        img_front, k_mat, dist, spec=spec, t_base_board=t_base_board
    )
    eth_mm, eth_deg = transform_error_mm_deg(eth["t_base_cam"], t_base_cam_true)

    # 2) Eye-in-Hand (wrist camera rigidly mounted on EE across 8 diverse 3D viewpoints -> AX=XB)
    t_ee_cam_true = _pose_4x4(
        np.array([[0.996, -0.052, 0.070], [0.056, 0.997, -0.052], [-0.067, 0.056, 0.996]]),
        np.array([0.045, -0.012, 0.032]),
    )
    u, _, vt = np.linalg.svd(t_ee_cam_true[:3, :3])
    t_ee_cam_true[:3, :3] = u @ vt
    viewpoints = [
        (np.array([0.36, -0.22, 0.46]), np.array([0.1, 0.95, 0.0])),
        (np.array([0.56, -0.18, 0.48]), np.array([-0.2, 0.9, 0.1])),
        (np.array([0.24, 0.14, 0.44]), np.array([0.3, 0.8, 0.2])),
        (np.array([0.58, 0.20, 0.45]), np.array([-0.4, 0.7, 0.1])),
        (np.array([0.40, 0.02, 0.50]), np.array([0.85, 0.4, 0.0])),
        (np.array([0.30, -0.10, 0.42]), np.array([-0.75, 0.5, 0.2])),
        (np.array([0.50, -0.24, 0.40]), np.array([0.5, -0.8, 0.1])),
        (np.array([0.46, 0.22, 0.47]), np.array([-0.6, -0.7, 0.15])),
    ]
    t_be_list: list[np.ndarray] = []
    t_cb_list: list[np.ndarray] = []
    eih_reprojs: list[float] = []
    inv_ee_cam = np.linalg.inv(t_ee_cam_true)
    for cam_pos, up_vec in viewpoints:
        t_bc = _look_at_cv(cam_pos, board_center, up_vec)
        t_be = t_bc @ inv_ee_cam
        t_cb_true = np.linalg.inv(t_bc) @ t_base_board
        img_w = _render_projected_board(
            board_rgb, spec, k_mat, t_cb_true, w, h, margin_m=margin_m
        )
        solved_w = solve_eye_to_hand_single_board(img_w, k_mat, dist, spec=spec)
        t_be_list.append(t_be)
        t_cb_list.append(solved_w["t_cam_board"])
        eih_reprojs.append(float(solved_w["reprojection_error_px"]))

    t_ee_cam_est = solve_hand_eye_ax_xb(t_be_list, t_cb_list, mount_type="eye_in_hand")
    eih_mm, eih_deg = transform_error_mm_deg(t_ee_cam_est, t_ee_cam_true)
    passed = eth_mm < 2.0 and eth_deg < 0.5 and eih_mm < 2.0 and eih_deg < 0.5

    return {
        "passed": passed,
        "robot_id": robot_id,
        "board_spec": spec.to_dict(),
        "eye_to_hand": {
            "translation_error_mm": eth_mm,
            "rotation_error_deg": eth_deg,
            "reprojection_error_px": round(float(eth["reprojection_error_px"]), 4),
            "corners_detected": int(eth["num_corners"]),
        },
        "eye_in_hand_ax_xb": {
            "poses_used": len(t_be_list),
            "translation_error_mm": eih_mm,
            "rotation_error_deg": eih_deg,
            "mean_reprojection_error_px": round(float(np.mean(eih_reprojs)), 4),
        },
    }
