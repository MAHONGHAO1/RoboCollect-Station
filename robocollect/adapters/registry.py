"""Central adapter discovery and factory registry."""

from __future__ import annotations

import importlib.util
from typing import Any

from .protocol import AdapterInfo, HardwareAdapter
from .synthetic import SyntheticRigAdapter
from .webcam import WebcamAdapter


def sim_extra_installed() -> bool:
    """Return True when gymnasium and mujoco are both importable."""
    return (
        importlib.util.find_spec("gymnasium") is not None
        and importlib.util.find_spec("mujoco") is not None
    )


def list_adapters(*, fps: int = 30, width: int = 640, height: int = 480) -> list[AdapterInfo]:
    """Return static descriptors for all built-in and optional adapters."""
    items: list[AdapterInfo] = [
        SyntheticRigAdapter(fps=fps, width=width, height=height).info(),
        WebcamAdapter(fps=fps, width=width, height=height).info(),
    ]
    if sim_extra_installed():
        from .gymnasium_sim import GymnasiumSimAdapter

        items.append(GymnasiumSimAdapter(fps=fps, width=width, height=height).info())
    else:
        items.append(
            AdapterInfo(
                adapter_id="gymnasium_sim",
                label="Gymnasium MuJoCo Sim ([sim])",
                robot_type="mujoco_reacher_v5",
                fps=fps,
                state_dim=10,
                action_dim=2,
                joint_names=tuple(f"obs_{i}" for i in range(10)),
                cameras=(),
                mode="physics_sim",
                available=False,
                unavailable_reason=(
                    "Optional [sim] extra not installed "
                    "(pip install 'robocollect-station[sim]')"
                ),
            )
        )
    return items


def create_adapter(
    adapter_id: str,
    *,
    fps: int = 30,
    width: int = 640,
    height: int = 480,
    options: dict[str, Any] | None = None,
) -> HardwareAdapter:
    """Instantiate a HardwareAdapter by registered id."""
    opts = options or {}
    if adapter_id == "synthetic":
        return SyntheticRigAdapter(
            fps=fps,
            width=width,
            height=height,
            seed=int(opts.get("seed", 42)),
        )
    if adapter_id == "webcam":
        return WebcamAdapter(
            device_index=int(opts.get("device_index", 0)),
            fps=fps,
            width=width,
            height=height,
        )
    if adapter_id == "gymnasium_sim":
        if not sim_extra_installed():
            raise RuntimeError(
                "Optional [sim] extra is not installed. Run: pip install 'robocollect-station[sim]'"
            )
        from .gymnasium_sim import GymnasiumSimAdapter

        return GymnasiumSimAdapter(
            env_id=str(opts.get("env_id", "Reacher-v5")),
            fps=fps,
            width=width,
            height=height,
        )
    raise ValueError(f"Unknown adapter_id: {adapter_id!r}")
