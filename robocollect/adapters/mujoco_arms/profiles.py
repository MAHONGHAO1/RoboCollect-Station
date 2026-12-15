"""Immutable kinematic and workspace profiles for Panda, SO-ARM100, and ALOHA bimanual."""

from __future__ import annotations

from dataclasses import dataclass

SUPPORTED_ROBOTS: tuple[str, ...] = ("franka_panda", "so_arm100", "aloha_bimanual")


@dataclass(frozen=True)
class ArmChainSpec:
    """Kinematic chain metadata for one controllable arm and its gripper."""

    name: str
    site_name: str
    arm_actuators: tuple[int, ...]
    gripper_actuator: int
    gripper_closed: float
    gripper_open: float
    home_ee: tuple[float, float, float]


@dataclass(frozen=True)
class RobotProfile:
    """Static physical specification for one supported MuJoCo robotic arm."""

    profile_id: str
    label: str
    robot_type: str
    description_module: str
    home_keyframe: str
    joint_names: tuple[str, ...]
    camera_map: tuple[tuple[str, str], ...]
    workspace_min: tuple[float, float, float]
    workspace_max: tuple[float, float, float]
    cube_start: tuple[float, float, float]
    cube_half_size: float
    tray_pos: tuple[float, float, float]
    arms: tuple[ArmChainSpec, ...]
    default_task: str
    ee_parent_body: str = ""
    ee_site_local_pos: tuple[float, float, float] = (0.0, 0.0, 0.0)
    wrist_cam_pos: tuple[float, float, float] = (0.0, 0.0, 0.0)
    wrist_cam_xyaxes: str = "0 -1 0 1 0 0"
    front_cam_pos: tuple[float, float, float] = (1.1, -0.75, 0.78)
    front_cam_target: tuple[float, float, float] = (0.35, 0.0, 0.18)


ROBOT_PROFILES: dict[str, RobotProfile] = {
    "franka_panda": RobotProfile(
        profile_id="franka_panda",
        label="Franka Emika Panda (7-DOF)",
        robot_type="franka_panda",
        description_module="panda_mj_description",
        home_keyframe="home",
        joint_names=(
            "panda_joint1",
            "panda_joint2",
            "panda_joint3",
            "panda_joint4",
            "panda_joint5",
            "panda_joint6",
            "panda_joint7",
            "panda_gripper",
        ),
        camera_map=(
            ("observation.images.cam_front", "rc_front"),
            ("observation.images.cam_wrist", "rc_wrist"),
        ),
        workspace_min=(0.24, -0.32, 0.055),
        workspace_max=(0.68, 0.32, 0.58),
        cube_start=(0.47, -0.15, 0.026),
        cube_half_size=0.025,
        tray_pos=(0.47, 0.17, 0.005),
        arms=(
            ArmChainSpec(
                name="right",
                site_name="rc_ee",
                arm_actuators=(0, 1, 2, 3, 4, 5, 6),
                gripper_actuator=7,
                gripper_closed=0.0,
                gripper_open=255.0,
                home_ee=(0.47, 0.0, 0.34),
            ),
        ),
        default_task="pick_cube_to_tray_franka_panda",
        ee_parent_body="hand",
        ee_site_local_pos=(0.0, 0.0, 0.105),
        wrist_cam_pos=(0.055, 0.0, 0.015),
        wrist_cam_xyaxes="0 1 0 1 0 0",
        front_cam_pos=(1.28, -0.88, 0.86),
        front_cam_target=(0.34, 0.0, 0.28),
    ),
    "so_arm100": RobotProfile(
        profile_id="so_arm100",
        label="SO-ARM100 Desktop Arm (6-DOF)",
        robot_type="so_arm100",
        description_module="so_arm100_mj_description",
        home_keyframe="home",
        joint_names=(
            "shoulder_pan",
            "shoulder_lift",
            "elbow_flex",
            "wrist_flex",
            "wrist_roll",
            "gripper",
        ),
        camera_map=(
            ("observation.images.cam_front", "rc_front"),
            ("observation.images.cam_wrist", "rc_wrist"),
        ),
        workspace_min=(-0.21, -0.33, 0.035),
        workspace_max=(0.21, -0.11, 0.30),
        cube_start=(-0.09, -0.22, 0.019),
        cube_half_size=0.018,
        tray_pos=(0.09, -0.22, 0.004),
        arms=(
            ArmChainSpec(
                name="right",
                site_name="rc_ee",
                arm_actuators=(0, 1, 2, 3, 4),
                gripper_actuator=5,
                gripper_closed=-0.15,
                gripper_open=1.45,
                home_ee=(0.0, -0.22, 0.17),
            ),
        ),
        default_task="pick_block_to_zone_so_arm100",
        ee_parent_body="Fixed_Jaw",
        ee_site_local_pos=(0.0, -0.075, 0.0),
        wrist_cam_pos=(0.0, 0.02, 0.068),
        wrist_cam_xyaxes="-1 0 0 0 0.22 0.975",
        front_cam_pos=(0.36, -0.52, 0.34),
        front_cam_target=(0.0, -0.15, 0.11),
    ),
    "aloha_bimanual": RobotProfile(
        profile_id="aloha_bimanual",
        label="ALOHA 2 Dual-Arm ViperX (14-DOF)",
        robot_type="aloha_bimanual",
        description_module="aloha_mj_description",
        home_keyframe="neutral_pose",
        joint_names=(
            "left_waist",
            "left_shoulder",
            "left_elbow",
            "left_forearm_roll",
            "left_wrist_angle",
            "left_wrist_rotate",
            "left_gripper",
            "right_waist",
            "right_shoulder",
            "right_elbow",
            "right_forearm_roll",
            "right_wrist_angle",
            "right_wrist_rotate",
            "right_gripper",
        ),
        camera_map=(
            ("observation.images.cam_high", "overhead_cam"),
            ("observation.images.cam_left_wrist", "wrist_cam_left"),
            ("observation.images.cam_right_wrist", "wrist_cam_right"),
        ),
        workspace_min=(-0.35, -0.22, 0.06),
        workspace_max=(0.35, 0.24, 0.42),
        cube_start=(-0.14, 0.01, 0.025),
        cube_half_size=0.022,
        tray_pos=(0.14, 0.01, 0.005),
        arms=(
            ArmChainSpec(
                name="left",
                site_name="left/gripper",
                arm_actuators=(0, 1, 2, 3, 4, 5),
                gripper_actuator=6,
                gripper_closed=0.003,
                gripper_open=0.037,
                home_ee=(-0.22, 0.0, 0.25),
            ),
            ArmChainSpec(
                name="right",
                site_name="right/gripper",
                arm_actuators=(7, 8, 9, 10, 11, 12),
                gripper_actuator=13,
                gripper_closed=0.003,
                gripper_open=0.037,
                home_ee=(0.22, 0.0, 0.25),
            ),
        ),
        default_task="bimanual_transfer_aloha_viperx",
    ),
}


def resolve_robot_profile(profile_id: str | None) -> RobotProfile:
    """Resolve profile_id with safe fallback to franka_panda."""
    key = (profile_id or "franka_panda").strip().lower()
    return ROBOT_PROFILES.get(key, ROBOT_PROFILES["franka_panda"])
