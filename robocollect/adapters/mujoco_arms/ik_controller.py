"""Real-time Damped Least-Squares Jacobian IK, expert pick-and-place, and 3D teleop state."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

import numpy as np

from .profiles import ArmChainSpec, RobotProfile


def _smoothstep(t: float) -> float:
    x = float(np.clip(t, 0.0, 1.0))
    return x * x * (3.0 - 2.0 * x)


def _lerp(a: np.ndarray, b: np.ndarray, t: float) -> np.ndarray:
    s = _smoothstep(t)
    return a * (1.0 - s) + b * s


@dataclass(frozen=True)
class ArmTarget:
    """Desired 3D end-effector target and normalized gripper opening (0=closed, 1=open)."""

    xyz: np.ndarray
    gripper: float
    phase: str


class TeleopController:
    """Thread-safe controller fusing autonomous expert demos with live 3D IK / gamepad teleop."""

    def __init__(self, profile: RobotProfile) -> None:
        self._profile = profile
        self._lock = threading.Lock()
        self._mode: str = "expert"
        self._active_arm: str = profile.arms[-1].name
        self._targets: dict[str, np.ndarray] = {
            arm.name: np.asarray(arm.home_ee, dtype=np.float64) for arm in profile.arms
        }
        self._grippers: dict[str, float] = {arm.name: 1.0 for arm in profile.arms}
        self._reset_pending = False
        self._ws_min = np.asarray(profile.workspace_min, dtype=np.float64)
        self._ws_max = np.asarray(profile.workspace_max, dtype=np.float64)

    @property
    def mode(self) -> str:
        with self._lock:
            return self._mode

    def consume_reset(self) -> bool:
        with self._lock:
            flag = self._reset_pending
            self._reset_pending = False
            return flag

    def _compute_next_pos(self, pos: np.ndarray, cmd: dict[str, Any]) -> tuple[np.ndarray, bool]:
        if all(k in cmd for k in ("target_x", "target_y", "target_z")):
            xyz = [float(cmd["target_x"]), float(cmd["target_y"]), float(cmd["target_z"])]
            return np.array(xyz, dtype=np.float64), True
        if any(k in cmd for k in ("dx", "dy", "dz")):
            scale = 0.018 if self._profile.profile_id == "so_arm100" else 0.028
            delta = np.array(
                [
                    float(np.clip(cmd.get("dx", 0.0), -1.0, 1.0)) * scale,
                    float(np.clip(cmd.get("dy", 0.0), -1.0, 1.0)) * scale,
                    float(np.clip(cmd.get("dz", 0.0), -1.0, 1.0)) * scale,
                ],
                dtype=np.float64,
            )
            return pos + delta, bool(np.linalg.norm(delta) > 1e-6)
        return pos, False

    def apply_command(self, cmd: dict[str, Any]) -> None:
        """Apply interactive 3D gizmo, keyboard, gamepad, or MCP teleoperation input."""
        with self._lock:
            if cmd.get("reset"):
                self._reset_pending = True
                for arm in self._profile.arms:
                    self._targets[arm.name] = np.asarray(arm.home_ee, dtype=np.float64)
                    self._grippers[arm.name] = 1.0
            if str(cmd.get("mode", "")) in ("expert", "teleop"):
                self._mode = str(cmd["mode"])
            if str(cmd.get("arm", "")) in self._targets:
                self._active_arm = str(cmd["arm"])
            arm_key = self._active_arm
            next_pos, moved = self._compute_next_pos(self._targets[arm_key], cmd)
            if moved:
                self._targets[arm_key] = np.clip(next_pos, self._ws_min, self._ws_max)
            if "gripper" in cmd:
                self._grippers[arm_key] = float(np.clip(cmd["gripper"], 0.0, 1.0))
            if (moved or "gripper" in cmd) and "mode" not in cmd:
                self._mode = "teleop"

    def compute_targets(
        self, elapsed_s: float, cube_xyz: np.ndarray
    ) -> dict[str, ArmTarget]:
        """Compute active 3D targets for every arm chain in this robot profile."""
        with self._lock:
            if self._mode == "teleop":
                return {
                    arm.name: ArmTarget(
                        xyz=self._targets[arm.name].copy(),
                        gripper=self._grippers[arm.name],
                        phase="teleop",
                    )
                    for arm in self._profile.arms
                }
        if self._profile.profile_id == "aloha_bimanual":
            targets = self._expert_bimanual(elapsed_s)
        else:
            targets = self._expert_single_arm(elapsed_s, cube_xyz)
        with self._lock:
            for name, tgt in targets.items():
                self._targets[name] = tgt.xyz.copy()
                self._grippers[name] = tgt.gripper
        return targets

    def _expert_single_arm(self, elapsed_s: float, _cube_xyz: np.ndarray) -> dict[str, ArmTarget]:
        arm = self._profile.arms[0]
        cube0 = np.asarray(self._profile.cube_start, dtype=np.float64)
        tray = np.asarray(self._profile.tray_pos, dtype=np.float64)
        lift = 0.10 if self._profile.profile_id == "so_arm100" else 0.18
        grasp_z = max(self._ws_min[2], cube0[2] + self._profile.cube_half_size * 0.45)
        above_cube = np.array([cube0[0], cube0[1], grasp_z + lift], dtype=np.float64)
        at_cube = np.array([cube0[0], cube0[1], grasp_z], dtype=np.float64)
        above_tray = np.array([tray[0], tray[1], grasp_z + lift], dtype=np.float64)
        at_tray = np.array([tray[0], tray[1], grasp_z + 0.012], dtype=np.float64)
        home = np.asarray(arm.home_ee, dtype=np.float64)

        cyc = elapsed_s % 8.4
        if cyc < 1.2:
            xyz, grip, phase = _lerp(home, above_cube, cyc / 1.2), 1.0, "approach"
        elif cyc < 2.2:
            xyz, grip, phase = _lerp(above_cube, at_cube, (cyc - 1.2) / 1.0), 1.0, "descend"
        elif cyc < 2.9:
            xyz, grip, phase = at_cube, 0.0, "grasp"
        elif cyc < 3.9:
            xyz, grip, phase = _lerp(at_cube, above_cube, (cyc - 2.9) / 1.0), 0.0, "lift"
        elif cyc < 5.3:
            xyz, grip, phase = _lerp(above_cube, above_tray, (cyc - 3.9) / 1.4), 0.0, "transport"
        elif cyc < 6.3:
            xyz, grip, phase = _lerp(above_tray, at_tray, (cyc - 5.3) / 1.0), 0.0, "lower"
        elif cyc < 7.0:
            xyz, grip, phase = at_tray, 1.0, "release"
        else:
            xyz, grip, phase = _lerp(at_tray, home, (cyc - 7.0) / 1.4), 1.0, "retract"
        clamped = np.clip(xyz, self._ws_min, self._ws_max)
        return {arm.name: ArmTarget(xyz=clamped, gripper=grip, phase=phase)}

    def _expert_bimanual(self, elapsed_s: float) -> dict[str, ArmTarget]:
        cube0 = np.asarray(self._profile.cube_start, dtype=np.float64)
        tray = np.asarray(self._profile.tray_pos, dtype=np.float64)
        mid = np.array([0.0, 0.01, 0.21], dtype=np.float64)
        mid_l = mid - np.array([0.03, 0.0, 0.0])
        mid_r = mid + np.array([0.03, 0.0, 0.0])
        r_stage = mid + np.array([0.08, 0.0, 0.0])
        l_home = np.asarray(self._profile.arms[0].home_ee, dtype=np.float64)
        r_home = np.asarray(self._profile.arms[1].home_ee, dtype=np.float64)
        l_above = np.array([cube0[0], cube0[1], 0.20], dtype=np.float64)
        l_pick = np.array([cube0[0], cube0[1], 0.07], dtype=np.float64)
        r_above = np.array([tray[0], tray[1], 0.20], dtype=np.float64)
        r_drop = np.array([tray[0], tray[1], 0.08], dtype=np.float64)

        cyc = elapsed_s % 9.6
        if cyc < 1.6:
            l_t = ArmTarget(_lerp(l_home, l_above, cyc / 1.6), 1.0, "left_approach")
            r_t = ArmTarget(r_home, 1.0, "right_ready")
        elif cyc < 3.0:
            p = (cyc - 1.6) / 1.4
            l_t = ArmTarget(_lerp(l_above, l_pick, p), 0.0 if cyc > 2.5 else 1.0, "left_grasp")
            r_t = ArmTarget(_lerp(r_home, r_stage, p), 1.0, "right_stage")
        elif cyc < 4.8:
            p = (cyc - 3.0) / 1.8
            l_t = ArmTarget(_lerp(l_pick, mid_l, p), 0.0, "handover")
            r_t = ArmTarget(_lerp(r_stage, mid_r, p), 1.0, "handover")
        elif cyc < 6.0:
            l_t = ArmTarget(mid_l, 1.0 if cyc > 5.4 else 0.0, "transfer")
            r_t = ArmTarget(mid_r, 0.0, "transfer")
        elif cyc < 7.8:
            p = (cyc - 6.0) / 1.8
            l_t = ArmTarget(_lerp(mid_l, l_home, p), 1.0, "right_place")
            r_t = ArmTarget(_lerp(mid_r, r_drop, p), 0.0, "right_place")
        else:
            l_t = ArmTarget(l_home, 1.0, "retract")
            r_t = ArmTarget(_lerp(r_drop, r_above, (cyc - 7.8) / 1.8), 1.0, "release")
        return {"left": l_t, "right": r_t}


def solve_dls_ik_step(
    *,
    mujoco: Any,
    model: Any,
    data: Any,
    arm: ArmChainSpec,
    site_id: int,
    dof_ids: tuple[int, ...],
    home_ctrl: np.ndarray,
    target_xyz: np.ndarray,
    gripper_norm: float,
    damping: float = 0.075,
    keep_vertical_z: bool = False,
) -> None:
    """Update data.ctrl for one arm via damped least-squares Jacobian IK + nullspace pull."""
    if site_id < 0 or not dof_ids:
        return
    jacp = np.zeros((3, model.nv), dtype=np.float64)
    jacr = np.zeros((3, model.nv), dtype=np.float64)
    mujoco.mj_jacSite(model, data, jacp, jacr if keep_vertical_z else None, site_id)
    j_pos = jacp[:, list(dof_ids)]
    err_pos = target_xyz - data.site_xpos[site_id]
    err_norm = float(np.linalg.norm(err_pos))
    if err_norm > 0.14:
        err_pos = err_pos * (0.14 / err_norm)

    if keep_vertical_z:
        z_cur = data.site_xmat[site_id].reshape(3, 3)[:, 2]
        rot_err = np.cross(z_cur, np.array([0.0, 0.0, -1.0], dtype=np.float64)) * 0.25
        j_task = np.vstack([j_pos, jacr[:2, list(dof_ids)] * 0.45])
        err_task = np.concatenate([err_pos, rot_err[:2]])
    else:
        j_task = j_pos
        err_task = err_pos

    dim = j_task.shape[0]
    jjt = j_task @ j_task.T + (damping * damping) * np.eye(dim)
    j_pinv = j_task.T @ np.linalg.solve(jjt, np.eye(dim))

    q_actual = np.array(
        [
            float(data.qpos[int(model.jnt_qposadr[int(model.actuator_trnid[idx, 0])])])
            for idx in arm.arm_actuators
        ],
        dtype=np.float64,
    )
    q_home = np.array([float(home_ctrl[idx]) for idx in arm.arm_actuators], dtype=np.float64)
    null_proj = np.eye(len(dof_ids)) - j_pinv @ j_task
    dq = 0.55 * (j_pinv @ err_task) + 0.08 * (null_proj @ (q_home - q_actual))
    max_step = float(np.max(np.abs(dq))) if dq.size else 0.0
    if max_step > 0.12:
        dq = dq * (0.12 / max_step)

    for local_i, act_idx in enumerate(arm.arm_actuators):
        lo, hi = (
            float(model.actuator_ctrlrange[act_idx, 0]),
            float(model.actuator_ctrlrange[act_idx, 1]),
        )
        data.ctrl[act_idx] = float(np.clip(q_actual[local_i] + dq[local_i], lo, hi))

    g_val = arm.gripper_closed + (arm.gripper_open - arm.gripper_closed) * float(
        np.clip(gripper_norm, 0.0, 1.0)
    )
    g_lo, g_hi = (
        float(model.actuator_ctrlrange[arm.gripper_actuator, 0]),
        float(model.actuator_ctrlrange[arm.gripper_actuator, 1]),
    )
    data.ctrl[arm.gripper_actuator] = float(np.clip(g_val, g_lo, g_hi))
