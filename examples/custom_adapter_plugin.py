"""Minimal 6-DOF custom robot adapter plugin example (zero core edits required)."""

from __future__ import annotations

import math
import time
from typing import Any

import numpy as np

from robocollect.adapters.protocol import AdapterInfo, CameraSpec, CapturedStep, HardwareAdapter
from robocollect.adapters.registry import AdapterRegistry


class SixDofDemoAdapter(HardwareAdapter):
    """Example external 6-DOF manipulator adapter for plugin extension verification."""

    def __init__(self, *, fps: int = 20, width: int = 160, height: int = 120) -> None:
        self._fps = int(fps)
        self._width = int(width)
        self._height = int(height)
        self._opened = False

    def info(self) -> AdapterInfo:
        return AdapterInfo(
            adapter_id="demo_six_dof",
            label="Custom 6-DOF Plugin Arm",
            robot_type="custom_six_dof_v1",
            fps=self._fps,
            state_dim=6,
            action_dim=6,
            joint_names=tuple(f"arm_j{i}" for i in range(6)),
            cameras=(CameraSpec("observation.images.wrist", self._width, self._height, self._fps),),
            mode="custom_plugin",
        )

    def open(self) -> None:
        self._opened = True

    def close(self) -> None:
        self._opened = False

    def probe(self) -> dict[str, Any]:
        return {"ok": True, "detail": "Custom 6-DOF plugin adapter ready"}

    def read_step(self, step_index: int, elapsed_s: float) -> CapturedStep:
        angles = np.array(
            [math.sin(elapsed_s * 1.5 + idx * 0.4) * 0.5 for idx in range(6)],
            dtype=np.float32,
        )
        frame = np.full((self._height, self._width, 3), 64 + (step_index * 7) % 120, dtype=np.uint8)
        return CapturedStep(
            seq=step_index,
            timestamp_s=round(elapsed_s, 6),
            monotonic_ns=time.perf_counter_ns(),
            state=angles,
            action=(angles * 1.05).astype(np.float32),
            images={"observation.images.wrist": frame},
            camera_status={"observation.images.wrist": "ok"},
        )


def register_adapter(registry: AdapterRegistry) -> None:
    """Entry-point callback compatible with robocollect.adapters."""
    registry.register(
        "demo_six_dof",
        lambda *, fps=20, width=160, height=120, options=None: SixDofDemoAdapter(
            fps=fps, width=width, height=height
        ),
        lambda fps, w, h: SixDofDemoAdapter(fps=fps, width=w, height=h).info(),
    )
