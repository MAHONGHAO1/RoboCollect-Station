"""Build MuJoCo scenes by augmenting DeepMind mujoco_menagerie assets via MjSpec."""

from __future__ import annotations

import importlib
import os
from dataclasses import dataclass
from typing import Any

import numpy as np

from ...calibration import extract_mujoco_calibration
from .procedural_mjcf import build_procedural_xml
from .profiles import RobotProfile


@dataclass(frozen=True)
class SceneHandles:
    """Resolved MuJoCo IDs and home targets for a compiled robot scene."""

    model: Any
    data: Any
    asset_source: str
    site_ids: dict[str, int]
    arm_dof_ids: dict[str, tuple[int, ...]]
    home_qpos: np.ndarray
    home_ctrl: np.ndarray
    cube_body_id: int
    cube_qpos_adr: int
    camera_names: dict[str, str]
    calibration: dict[str, Any]


def _lookat_xyaxes(
    pos: tuple[float, float, float], target: tuple[float, float, float]
) -> list[float]:
    eye = np.asarray(pos, dtype=np.float64)
    tgt = np.asarray(target, dtype=np.float64)
    fwd = tgt - eye
    fwd /= max(float(np.linalg.norm(fwd)), 1e-9)
    world_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    right = np.cross(fwd, world_up)
    if float(np.linalg.norm(right)) < 1e-6:
        right = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    else:
        right /= float(np.linalg.norm(right))
    up = np.cross(right, fwd)
    return [
        float(right[0]),
        float(right[1]),
        float(right[2]),
        float(up[0]),
        float(up[1]),
        float(up[2]),
    ]


def _inject_studio_props(spec: Any, mujoco: Any, profile: RobotProfile) -> None:
    """Attach dark studio floor, lighting, manipulation cube, tray, and cameras."""
    spec.visual.global_.offwidth = max(int(spec.visual.global_.offwidth), 1280)
    spec.visual.global_.offheight = max(int(spec.visual.global_.offheight), 960)

    if profile.profile_id != "aloha_bimanual":
        spec.add_texture(
            name="rc_sky",
            type=mujoco.mjtTexture.mjTEXTURE_SKYBOX,
            builtin=mujoco.mjtBuiltin.mjBUILTIN_GRADIENT,
            rgb1=[0.09, 0.11, 0.15],
            rgb2=[0.03, 0.04, 0.06],
            width=256,
            height=256,
        )
        spec.add_texture(
            name="rc_grid_tex",
            type=mujoco.mjtTexture.mjTEXTURE_2D,
            builtin=mujoco.mjtBuiltin.mjBUILTIN_CHECKER,
            rgb1=[0.11, 0.13, 0.17],
            rgb2=[0.14, 0.17, 0.22],
            mark=mujoco.mjtMark.mjMARK_EDGE,
            markrgb=[0.20, 0.25, 0.32],
            width=512,
            height=512,
        )
        spec.add_material(
            name="rc_bench_mat",
            textures=["", "rc_grid_tex", "", "", "", "", "", "", "", ""],
            texrepeat=[12.0, 12.0],
            reflectance=0.06,
        )
        spec.worldbody.add_geom(
            name="rc_bench_floor",
            type=mujoco.mjtGeom.mjGEOM_PLANE,
            size=[2.5, 2.5, 0.05],
            material="rc_bench_mat",
            friction=[1.0, 0.005, 0.0001],
        )
        spec.worldbody.add_light(
            pos=[0.9, -0.7, 1.9],
            dir=[-0.4, 0.3, -1.0],
            diffuse=[0.95, 0.96, 1.0],
            castshadow=True,
        )
        spec.worldbody.add_light(
            pos=[-0.8, 0.8, 1.4],
            dir=[0.4, -0.4, -1.0],
            diffuse=[0.35, 0.45, 0.62],
            castshadow=False,
        )
        spec.worldbody.add_camera(
            name="rc_front",
            pos=list(profile.front_cam_pos),
            xyaxes=_lookat_xyaxes(profile.front_cam_pos, profile.front_cam_target),
            fovy=42.0,
        )

    tx, ty, tz = profile.tray_pos
    ts = max(0.048, profile.cube_half_size * 2.6)
    tray_body = spec.worldbody.add_body(name="rc_tray", pos=[tx, ty, tz])
    tray_body.add_geom(
        name="rc_tray_geom",
        type=mujoco.mjtGeom.mjGEOM_BOX,
        size=[ts, ts, 0.004],
        rgba=[0.06, 0.72, 0.51, 0.88],
    )

    cx, cy, cz = profile.cube_start
    ch = profile.cube_half_size
    cube_body = spec.worldbody.add_body(name="rc_cube", pos=[cx, cy, cz])
    cube_body.add_freejoint(name="rc_cube_joint")
    cube_body.add_geom(
        name="rc_cube_geom",
        type=mujoco.mjtGeom.mjGEOM_BOX,
        size=[ch, ch, ch],
        rgba=[0.96, 0.28, 0.36, 1.0],
        mass=0.06,
        condim=4,
        friction=[1.4, 0.02, 0.001],
    )

    if profile.ee_parent_body:
        ee_body = spec.body(profile.ee_parent_body)
        if ee_body is not None:
            ee_body.add_site(
                name="rc_ee",
                pos=list(profile.ee_site_local_pos),
                size=[0.01, 0.01, 0.01],
                rgba=[0.22, 0.74, 0.97, 0.75],
            )
            axes = [float(v) for v in profile.wrist_cam_xyaxes.split()]
            ee_body.add_camera(
                name="rc_wrist",
                pos=list(profile.wrist_cam_pos),
                xyaxes=axes,
                fovy=68.0,
            )


def _try_load_menagerie(mujoco: Any, profile: RobotProfile) -> tuple[Any, str] | None:
    if os.environ.get("ROBOCOLLECT_OFFLINE_SIM", "").strip() == "1":
        return None
    try:
        desc = importlib.import_module(f"robot_descriptions.{profile.description_module}")
        xml_path = str(desc.MJCF_PATH)
        spec = mujoco.MjSpec.from_file(xml_path)
        _inject_studio_props(spec, mujoco, profile)
        # Drop pre-existing keyframes whose qpos length won't include the added cube freejoint
        for key in list(spec.keys):
            spec.delete(key)
        model = spec.compile()
        return model, "mujoco_menagerie"
    except Exception:
        return None


def _resolve_initial_pose(
    mujoco: Any, model: Any, profile: RobotProfile
) -> tuple[np.ndarray, np.ndarray]:
    data = mujoco.MjData(model)
    if profile.profile_id == "franka_panda":
        home_ctrl = np.array([0.0, 0.12, 0.0, -1.78, 0.0, 1.88, 0.785, 220.0], dtype=np.float64)
        q_arm = np.array([0.0, 0.12, 0.0, -1.78, 0.0, 1.88, 0.785, 0.035, 0.035], dtype=np.float64)
    elif profile.profile_id == "so_arm100":
        home_ctrl = np.array([0.0, -1.15, 1.35, 1.15, -1.57, 0.7], dtype=np.float64)
        q_arm = home_ctrl.copy()
    else:
        one_ctrl = [0.0, -0.78, 1.05, 0.0, -0.25, 0.0, 0.032]
        one_q = [0.0, -0.78, 1.05, 0.0, -0.25, 0.0, 0.032, 0.032]
        home_ctrl = np.array(one_ctrl * 2, dtype=np.float64)
        q_arm = np.array(one_q * 2, dtype=np.float64)
    kid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_KEY, profile.home_keyframe)
    if kid >= 0:
        mujoco.mj_resetDataKeyframe(model, data, kid)
    else:
        n_q = min(len(q_arm), model.nq)
        data.qpos[:n_q] = q_arm[:n_q]
        n_u = min(len(home_ctrl), model.nu)
        data.ctrl[:n_u] = home_ctrl[:n_u]
        j_id = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, "rc_cube_joint")
        if j_id >= 0:
            adr = int(model.jnt_qposadr[j_id])
            data.qpos[adr : adr + 3] = np.asarray(profile.cube_start, dtype=np.float64)
            data.qpos[adr + 3 : adr + 7] = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float64)
    mujoco.mj_forward(model, data)
    return data.qpos.copy(), data.ctrl.copy()


def build_robot_scene(
    profile: RobotProfile, *, width: int = 360, height: int = 270
) -> SceneHandles:
    """Compile MuJoCo model and resolve site, actuator-DOF, cube, and camera handles."""
    import mujoco

    loaded = _try_load_menagerie(mujoco, profile)
    if loaded is not None:
        model, asset_source = loaded
    else:
        model = mujoco.MjModel.from_xml_string(build_procedural_xml(profile))
        asset_source = "procedural_mjcf"

    model.opt.timestep = 0.004
    model.vis.quality.offsamples = 0
    model.vis.quality.shadowsize = 0
    home_qpos, home_ctrl = _resolve_initial_pose(mujoco, model, profile)
    data = mujoco.MjData(model)
    data.qpos[:] = home_qpos
    data.ctrl[:] = home_ctrl
    mujoco.mj_forward(model, data)

    site_ids: dict[str, int] = {}
    arm_dof_ids: dict[str, tuple[int, ...]] = {}
    for arm in profile.arms:
        sid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, arm.site_name)
        site_ids[arm.name] = int(sid)
        dofs: list[int] = []
        for act_idx in arm.arm_actuators:
            jnt_id = int(model.actuator_trnid[act_idx, 0])
            dofs.append(int(model.jnt_dofadr[jnt_id]))
        arm_dof_ids[arm.name] = tuple(dofs)

    cube_body_id = int(mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "rc_cube"))
    cube_jnt_id = int(mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, "rc_cube_joint"))
    cube_qpos_adr = int(model.jnt_qposadr[cube_jnt_id]) if cube_jnt_id >= 0 else -1
    camera_names = {le_key: mj_cam for le_key, mj_cam in profile.camera_map}
    cal = extract_mujoco_calibration(
        mujoco, model, data, robot_type=profile.robot_type,
        camera_map=profile.camera_map, width=width, height=height, ee_site_ids=site_ids,
    ).to_dict()

    return SceneHandles(
        model=model, data=data, asset_source=asset_source, site_ids=site_ids,
        arm_dof_ids=arm_dof_ids, home_qpos=home_qpos, home_ctrl=home_ctrl,
        cube_body_id=cube_body_id, cube_qpos_adr=cube_qpos_adr,
        camera_names=camera_names, calibration=cal,
    )


def render_headless_fallback(
    handles: SceneHandles, width: int, height: int, cam_index: int
) -> np.ndarray:
    """CPU orthographic fallback used only when a headless host lacks OpenGL >= 2.0 FBO."""
    img = np.full((height, width, 3), (12, 16, 24), dtype=np.uint8)
    img[::24, :, :] = (24, 32, 46)
    img[:, ::24, :] = (24, 32, 46)
    xpos = np.asarray(handles.data.xpos, dtype=np.float64)
    ax0, ax1 = (0, 2) if cam_index % 2 == 0 else (1, 2)
    for idx in range(1, min(len(xpos), 40)):
        px = int(np.clip((xpos[idx, ax0] + 0.6) / 1.2 * (width - 12) + 6, 4, width - 5))
        py = int(np.clip((0.75 - xpos[idx, ax1]) / 0.9 * (height - 12) + 6, 4, height - 5))
        color = (244, 63, 94) if idx == handles.cube_body_id else (56, 189, 248)
        img[py - 3 : py + 4, px - 3 : px + 4] = color
    return img
