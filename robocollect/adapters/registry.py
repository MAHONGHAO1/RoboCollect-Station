"""Pluggable HardwareAdapter registry with importlib.metadata entry_points discovery."""

from __future__ import annotations

import importlib.metadata
import importlib.util
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .lerobot_robot import LeRobotHardwareAdapter
from .protocol import AdapterInfo, HardwareAdapter
from .synthetic import SyntheticRigAdapter
from .webcam import WebcamAdapter

ADAPTER_ENTRY_POINT_GROUP = "robocollect.adapters"

AdapterFactory = Callable[..., HardwareAdapter]
AdapterInfoFactory = Callable[[int, int, int], AdapterInfo]


@dataclass(frozen=True)
class AdapterRegistration:
    """Registered adapter factory and static descriptor provider."""

    adapter_id: str
    factory: AdapterFactory
    descriptor: AdapterInfoFactory


def sim_extra_installed() -> bool:
    """Return True when mujoco physics engine is importable."""
    return importlib.util.find_spec("mujoco") is not None


def _gym_sim_installed() -> bool:
    return (
        importlib.util.find_spec("gymnasium") is not None
        and importlib.util.find_spec("mujoco") is not None
    )


def _mujoco_arm_descriptor(fps: int, width: int, height: int) -> AdapterInfo:
    from .mujoco_arms import MuJoCoArmAdapter

    return MuJoCoArmAdapter(
        robot_id="franka_panda",
        fps=fps,
        width=min(width, 360),
        height=min(height, 270),
    ).info()


def _mujoco_arm_factory(
    *, fps: int = 30, width: int = 360, height: int = 270, options: dict[str, Any] | None = None
) -> HardwareAdapter:
    if not sim_extra_installed():
        raise RuntimeError(
            "Optional [sim] extra is not installed. Run: pip install 'robocollect-station[sim]'"
        )
    from .mujoco_arms import MuJoCoArmAdapter

    opts = options or {}
    robot_id = str(opts.get("env_id") or opts.get("robot_id") or "franka_panda")
    max_w, max_h = (288, 216) if robot_id == "aloha_bimanual" else (360, 270)
    return MuJoCoArmAdapter(
        robot_id=robot_id,
        fps=fps,
        width=min(width, max_w),
        height=min(height, max_h),
    )


def _sim_descriptor(fps: int, width: int, height: int) -> AdapterInfo:
    if _gym_sim_installed():
        from .gymnasium_sim import GymnasiumSimAdapter

        return GymnasiumSimAdapter(fps=fps, width=width, height=height).info()
    return AdapterInfo(
        adapter_id="gymnasium_sim",
        label="Gymnasium MuJoCo Legacy ([sim])",
        robot_type="mujoco_reacher_v5",
        fps=fps,
        state_dim=10,
        action_dim=2,
        joint_names=tuple(f"sim_obs_{i}" for i in range(10)),
        cameras=(),
        mode="physics_sim",
        available=False,
        unavailable_reason=(
            "Optional [sim] extra not installed (pip install 'robocollect-station[sim]')"
        ),
        env_options=("Reacher-v5", "Pusher-v5"),
        active_env="Reacher-v5",
    )


def _sim_factory(
    *, fps: int = 30, width: int = 640, height: int = 480, options: dict[str, Any] | None = None
) -> HardwareAdapter:
    if not _gym_sim_installed():
        raise RuntimeError(
            "Optional [sim] extra is not installed. Run: pip install 'robocollect-station[sim]'"
        )
    from .gymnasium_sim import GymnasiumSimAdapter

    opts = options or {}
    return GymnasiumSimAdapter(
        env_id=str(opts.get("env_id", "Reacher-v5")),
        fps=fps,
        width=width,
        height=height,
    )


class AdapterRegistry:
    """Extensible registry decoupling core engine from concrete hardware drivers."""

    def __init__(self) -> None:
        self._items: dict[str, AdapterRegistration] = {}
        self._entry_points_loaded = False
        self._register_builtins()

    def _register_builtins(self) -> None:
        self.register("mujoco_arm", _mujoco_arm_factory, _mujoco_arm_descriptor)
        self.register(
            "synthetic",
            lambda *, fps=30, width=640, height=480, options=None: SyntheticRigAdapter(
                fps=fps, width=width, height=height, seed=int((options or {}).get("seed", 42))
            ),
            lambda fps, w, h: SyntheticRigAdapter(fps=fps, width=w, height=h).info(),
        )
        self.register(
            "webcam",
            lambda *, fps=30, width=640, height=480, options=None: WebcamAdapter(
                device_index=int((options or {}).get("device_index", 0)),
                camera_indices=tuple(int(i) for i in (options or {}).get("camera_indices", ()))
                or None,
                fps=fps,
                width=width,
                height=height,
            ),
            lambda fps, w, h: WebcamAdapter(fps=fps, width=w, height=h).info(),
        )
        self.register("gymnasium_sim", _sim_factory, _sim_descriptor)
        self.register(
            "lerobot_robot",
            lambda *, fps=30, width=640, height=480, options=None: LeRobotHardwareAdapter(
                robot_type=str((options or {}).get("robot_type", "so101_follower")),
                fps=fps,
                width=width,
                height=height,
                cameras=(options or {}).get("cameras"),
                robot=(options or {}).get("robot"),
                teleop=(options or {}).get("teleop"),
                robot_config=(options or {}).get("robot_config"),
                teleop_config=(options or {}).get("teleop_config"),
            ),
            lambda fps, w, h: LeRobotHardwareAdapter(fps=fps, width=w, height=h).info(),
        )

    def _discover_entry_points(self) -> None:
        if self._entry_points_loaded:
            return
        self._entry_points_loaded = True
        for ep in importlib.metadata.entry_points(group=ADAPTER_ENTRY_POINT_GROUP):
            registrar = ep.load()
            if callable(registrar):
                registrar(self)

    def register(
        self,
        adapter_id: str,
        factory: AdapterFactory,
        descriptor: AdapterInfoFactory,
    ) -> None:
        self._items[adapter_id] = AdapterRegistration(adapter_id, factory, descriptor)

    def unregister(self, adapter_id: str) -> None:
        self._items.pop(adapter_id, None)

    def list_all(self, *, fps: int = 30, width: int = 640, height: int = 480) -> list[AdapterInfo]:
        self._discover_entry_points()
        return [reg.descriptor(fps, width, height) for reg in self._items.values()]

    def create(
        self,
        adapter_id: str,
        *,
        fps: int = 30,
        width: int = 640,
        height: int = 480,
        options: dict[str, Any] | None = None,
    ) -> HardwareAdapter:
        self._discover_entry_points()
        reg = self._items.get(adapter_id)
        if reg is None:
            raise ValueError(f"Unknown adapter_id: {adapter_id!r}")
        return reg.factory(fps=fps, width=width, height=height, options=options)


ADAPTER_REGISTRY = AdapterRegistry()


def list_adapters(*, fps: int = 30, width: int = 640, height: int = 480) -> list[AdapterInfo]:
    """List descriptors for all registered adapters."""
    return ADAPTER_REGISTRY.list_all(fps=fps, width=width, height=height)


def create_adapter(
    adapter_id: str,
    *,
    fps: int = 30,
    width: int = 640,
    height: int = 480,
    options: dict[str, Any] | None = None,
) -> HardwareAdapter:
    """Instantiate a registered HardwareAdapter by id."""
    return ADAPTER_REGISTRY.create(
        adapter_id, fps=fps, width=width, height=height, options=options
    )
