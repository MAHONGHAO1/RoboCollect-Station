"""MuJoCo multi-camera robotic arm adapter supporting Panda, SO-ARM100, and ALOHA."""

from __future__ import annotations

import contextlib
import importlib.util
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np

from ..protocol import AdapterInfo, CameraSpec, CapturedStep, HardwareAdapter
from .ik_controller import ArmTarget, TeleopController, solve_dls_ik_step
from .profiles import SUPPORTED_ROBOTS, RobotProfile, resolve_robot_profile
from .scene_builder import SceneHandles, build_robot_scene, render_headless_fallback


def mujoco_extra_installed() -> bool:
    """Return True when the core mujoco physics engine is importable."""
    return importlib.util.find_spec("mujoco") is not None


class MuJoCoArmAdapter(HardwareAdapter):
    """Thread-pinned multi-camera MuJoCo robotic arm adapter with real-time IK teleop."""

    def __init__(
        self,
        *,
        robot_id: str = "franka_panda",
        fps: int = 30,
        width: int = 480,
        height: int = 360,
    ) -> None:
        self._profile: RobotProfile = resolve_robot_profile(robot_id)
        fps_caps = {"franka_panda": 20, "so_arm100": 25, "aloha_bimanual": 10}
        self._fps = min(int(fps), fps_caps.get(self._profile.profile_id, int(fps)))
        is_aloha = self._profile.profile_id == "aloha_bimanual"
        self._width = min(int(width), 320) if is_aloha else int(width)
        self._height = min(int(height), 240) if is_aloha else int(height)
        self._executor: ThreadPoolExecutor | None = None
        self._handles: SceneHandles | None = None
        self._renderer: Any = None
        self._teleop = TeleopController(self._profile)
        self._held_by_arm: str | None = None
        self._last_cycle_idx = -1
        self._cameras = tuple(
            CameraSpec(le_key, self._width, self._height, self._fps)
            for le_key, _ in self._profile.camera_map
        )

    def _ensure_executor(self) -> ThreadPoolExecutor:
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mujoco-arm-gl")
        return self._executor

    def info(self) -> AdapterInfo:
        n_act = len(self._profile.joint_names)
        return AdapterInfo(
            adapter_id="mujoco_arm",
            label="MuJoCo 3D Robot Arms",
            robot_type=self._profile.robot_type,
            fps=self._fps,
            state_dim=n_act,
            action_dim=n_act,
            joint_names=self._profile.joint_names,
            cameras=self._cameras,
            mode="physics_sim",
            available=mujoco_extra_installed(),
            unavailable_reason=""
            if mujoco_extra_installed()
            else "Optional [sim] extra not installed (pip install 'robocollect-station[sim]')",
            env_options=SUPPORTED_ROBOTS,
            active_env=self._profile.profile_id,
        )

    def _open_on_gl_thread(self) -> None:
        if self._handles is not None:
            return
        import mujoco

        handles = build_robot_scene(self._profile, width=self._width, height=self._height)
        renderer: Any = None
        try:
            renderer = mujoco.Renderer(handles.model, height=self._height, width=self._width)
            renderer.scene.flags[mujoco.mjtRndFlag.mjRND_SHADOW] = False
            renderer.scene.flags[mujoco.mjtRndFlag.mjRND_REFLECTION] = False
            for mj_cam in handles.camera_names.values():
                renderer.update_scene(handles.data, camera=mj_cam)
                _ = renderer.render()
        except Exception:
            if renderer is not None:
                with contextlib.suppress(Exception):
                    renderer.close()
            renderer = None
        self._handles = handles
        self._renderer = renderer

    def open(self) -> None:
        self._ensure_executor().submit(self._open_on_gl_thread).result()

    def _close_on_gl_thread(self) -> None:
        if self._renderer is not None:
            with contextlib.suppress(Exception):
                self._renderer.close()
            self._renderer = None
        self._handles = None

    def close(self) -> None:
        executor = self._executor
        if executor is None:
            return
        try:
            executor.submit(self._close_on_gl_thread).result(timeout=5.0)
        finally:
            self._executor = None
            executor.shutdown(wait=True)

    def set_control_input(self, command: dict[str, Any]) -> None:
        self._teleop.apply_command(command)

    def get_calibration(self) -> dict[str, Any]:
        return dict(self._handles.calibration) if self._handles else super().get_calibration()

    def _probe_on_gl_thread(self) -> tuple[CapturedStep, float]:
        self._open_on_gl_thread()
        _ = self._step_on_gl_thread(0, 0.0)
        t0 = time.perf_counter()
        step = self._step_on_gl_thread(1, 1.0 / max(1, self._fps))
        return step, (time.perf_counter() - t0) * 1000.0

    def probe(self) -> dict[str, Any]:
        try:
            step, elapsed_ms = self._ensure_executor().submit(self._probe_on_gl_thread).result()
            return {
                "ok": True,
                "adapter_id": "mujoco_arm",
                "robot_id": self._profile.profile_id,
                "asset_source": step.extras.get("asset_source", "unknown"),
                "sample_ms": round(elapsed_ms, 3),
                "cameras_ready": list(step.images.keys()),
                "state_shape": list(step.state.shape),
            }
        except Exception as exc:
            return {"ok": False, "adapter_id": "mujoco_arm", "error": str(exc)}

    def _reset_cube(self, mujoco: Any, handles: SceneHandles) -> None:
        self._held_by_arm = None
        if handles.cube_qpos_adr >= 0:
            adr = handles.cube_qpos_adr
            c_pos = np.asarray(self._profile.cube_start, dtype=np.float64)
            handles.data.qpos[adr : adr + 3] = c_pos
            handles.data.qpos[adr + 3 : adr + 7] = [1.0, 0.0, 0.0, 0.0]
            handles.data.qvel[:] = 0.0
            mujoco.mj_forward(handles.model, handles.data)

    def _update_grasp_physics(
        self, handles: SceneHandles, targets: dict[str, ArmTarget]
    ) -> None:
        """Assist rigid-body grasp weld when a closed gripper is centered on the cube."""
        if handles.cube_qpos_adr < 0 or handles.cube_body_id < 0:
            return
        cube_pos = handles.data.xpos[handles.cube_body_id]
        grip_tol = self._profile.cube_half_size * 3.4
        if self._held_by_arm is not None:
            tgt = targets.get(self._held_by_arm)
            if tgt is None or tgt.gripper > 0.45:
                self._held_by_arm = None
        if self._held_by_arm is None:
            for arm in self._profile.arms:
                tgt = targets.get(arm.name)
                sid = handles.site_ids.get(arm.name, -1)
                if tgt is None or sid < 0 or tgt.gripper > 0.35:
                    continue
                if float(np.linalg.norm(handles.data.site_xpos[sid] - cube_pos)) < grip_tol:
                    self._held_by_arm = arm.name
                    break
        if self._held_by_arm is not None:
            sid = handles.site_ids.get(self._held_by_arm, -1)
            if sid >= 0:
                adr = handles.cube_qpos_adr
                handles.data.qpos[adr : adr + 3] = handles.data.site_xpos[sid]
                handles.data.qpos[adr + 3 : adr + 7] = [1.0, 0.0, 0.0, 0.0]

    def _read_actuator_state(self, handles: SceneHandles) -> np.ndarray:
        vals: list[float] = []
        for act_idx in range(len(self._profile.joint_names)):
            jnt_id = int(handles.model.actuator_trnid[act_idx, 0])
            q_adr = int(handles.model.jnt_qposadr[jnt_id])
            vals.append(float(handles.data.qpos[q_adr]))
        return np.asarray(vals, dtype=np.float32)

    def _build_scene_extras(
        self, handles: SceneHandles, targets: dict[str, ArmTarget]
    ) -> dict[str, Any]:
        ee_map: dict[str, list[float]] = {}
        tgt_map: dict[str, list[float]] = {}
        grip_map: dict[str, float] = {}
        phase = "idle"
        for arm in self._profile.arms:
            sid = handles.site_ids.get(arm.name, -1)
            ee = handles.data.site_xpos[sid] if sid >= 0 else np.asarray(arm.home_ee)
            ee_map[arm.name] = [round(float(v), 4) for v in ee]
            tgt = targets[arm.name]
            tgt_map[arm.name] = [round(float(v), 4) for v in tgt.xyz]
            grip_map[arm.name] = round(float(tgt.gripper), 3)
            phase = tgt.phase
        cube_pos = (
            [round(float(v), 4) for v in handles.data.xpos[handles.cube_body_id]]
            if handles.cube_body_id >= 0
            else list(self._profile.cube_start)
        )
        primary = self._profile.arms[-1].name
        return {
            "robot_profile": self._profile.profile_id,
            "asset_source": handles.asset_source,
            "control_mode": self._teleop.mode,
            "phase": phase,
            "ee_pos": ee_map[primary],
            "target_pos": tgt_map[primary],
            "gripper": grip_map[primary],
            "arms": {
                name: {
                    "ee_pos": ee_map[name],
                    "target_pos": tgt_map[name],
                    "gripper": grip_map[name],
                }
                for name in ee_map
            },
            "cube_pos": cube_pos,
            "tray_pos": [round(float(v), 4) for v in self._profile.tray_pos],
            "held_by_arm": self._held_by_arm or "",
            "workspace_min": list(self._profile.workspace_min),
            "workspace_max": list(self._profile.workspace_max),
        }

    def _step_on_gl_thread(self, step_index: int, elapsed_s: float) -> CapturedStep:
        import mujoco

        if self._handles is None:
            self._open_on_gl_thread()
        handles = self._handles
        assert handles is not None

        cyc_period = 9.6 if self._profile.profile_id == "aloha_bimanual" else 8.4
        cyc_idx = int(elapsed_s // cyc_period)
        if self._teleop.consume_reset() or (
            self._teleop.mode == "expert" and cyc_idx != self._last_cycle_idx
        ):
            self._last_cycle_idx = cyc_idx
            self._reset_cube(mujoco, handles)

        cube_xyz = (
            handles.data.xpos[handles.cube_body_id].copy()
            if handles.cube_body_id >= 0
            else np.asarray(self._profile.cube_start, dtype=np.float64)
        )
        targets = self._teleop.compute_targets(elapsed_s, cube_xyz)
        keep_vert = self._profile.profile_id == "franka_panda"
        substeps = 3 if self._profile.profile_id == "aloha_bimanual" else 5
        for _ in range(substeps):
            for arm in self._profile.arms:
                tgt = targets[arm.name]
                solve_dls_ik_step(
                    mujoco=mujoco,
                    model=handles.model,
                    data=handles.data,
                    arm=arm,
                    site_id=handles.site_ids[arm.name],
                    dof_ids=handles.arm_dof_ids[arm.name],
                    home_ctrl=handles.home_ctrl,
                    target_xyz=tgt.xyz,
                    gripper_norm=tgt.gripper,
                    keep_vertical_z=keep_vert,
                )
            mujoco.mj_step(handles.model, handles.data)
            self._update_grasp_physics(handles, targets)
        mujoco.mj_forward(handles.model, handles.data)

        images: dict[str, np.ndarray] = {}
        cam_status: dict[str, str] = {}
        for cam_i, (le_key, mj_cam) in enumerate(handles.camera_names.items()):
            if self._renderer is not None:
                self._renderer.update_scene(handles.data, camera=mj_cam)
                images[le_key] = np.asarray(self._renderer.render(), dtype=np.uint8).copy()
            else:
                images[le_key] = render_headless_fallback(handles, self._width, self._height, cam_i)
            cam_status[le_key] = "ok"

        state = self._read_actuator_state(handles)
        action = np.asarray(handles.data.ctrl[: len(self._profile.joint_names)], dtype=np.float32)
        return CapturedStep(
            seq=step_index, timestamp_s=round(elapsed_s, 6), monotonic_ns=time.perf_counter_ns(),
            state=state, action=action.copy(), images=images, camera_status=cam_status,
            extras=self._build_scene_extras(handles, targets),
        )

    def read_step(self, step_index: int, elapsed_s: float) -> CapturedStep:
        fut = self._ensure_executor().submit(self._step_on_gl_thread, step_index, elapsed_s)
        return fut.result()
