"""MuJoCo multi-camera 3D robotic arm simulation adapters (Panda, SO-ARM100, ALOHA)."""

from .adapter import MuJoCoArmAdapter, mujoco_extra_installed
from .profiles import ROBOT_PROFILES, SUPPORTED_ROBOTS, RobotProfile, resolve_robot_profile

__all__ = [
    "MuJoCoArmAdapter",
    "ROBOT_PROFILES",
    "SUPPORTED_ROBOTS",
    "RobotProfile",
    "mujoco_extra_installed",
    "resolve_robot_profile",
]
