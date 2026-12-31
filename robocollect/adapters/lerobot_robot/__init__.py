"""Optional LeRobot physical robot adapter with dual-path camera ownership."""

from __future__ import annotations

from .adapter import LeRobotHardwareAdapter, lerobot_extra_installed
from .camera_bridge import (
    MultiUsbCameraBridge,
    import_lerobot_camera_config,
    partition_camera_configs,
)

__all__ = [
    "LeRobotHardwareAdapter",
    "MultiUsbCameraBridge",
    "import_lerobot_camera_config",
    "lerobot_extra_installed",
    "partition_camera_configs",
]
