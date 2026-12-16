"""Core hardware adapter protocol and immutable frame/state contracts."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass(frozen=True)
class CameraSpec:
    """Declared RGB video stream specification for downstream dataset sinks."""

    key: str
    width: int
    height: int
    fps: int


@dataclass(frozen=True)
class AdapterInfo:
    """Static capability descriptor exposed by every HardwareAdapter."""

    adapter_id: str
    label: str
    robot_type: str
    fps: int
    state_dim: int
    action_dim: int
    joint_names: tuple[str, ...]
    cameras: tuple[CameraSpec, ...]
    mode: str
    available: bool = True
    unavailable_reason: str = ""
    env_options: tuple[str, ...] = ()
    active_env: str = ""

    def to_dict(self) -> dict[str, Any]:
        """Serialize descriptor into JSON-safe dictionary."""
        return {
            "adapter_id": self.adapter_id,
            "label": self.label,
            "robot_type": self.robot_type,
            "fps": self.fps,
            "state_dim": self.state_dim,
            "action_dim": self.action_dim,
            "joint_names": list(self.joint_names),
            "cameras": [
                {"key": c.key, "width": c.width, "height": c.height, "fps": c.fps}
                for c in self.cameras
            ],
            "mode": self.mode,
            "available": self.available,
            "unavailable_reason": self.unavailable_reason,
            "env_options": list(self.env_options),
            "active_env": self.active_env,
        }


@dataclass
class CapturedStep:
    """Single synchronized edge sample produced by an adapter."""

    seq: int
    timestamp_s: float
    monotonic_ns: int
    state: np.ndarray
    action: np.ndarray
    images: dict[str, np.ndarray]
    camera_status: dict[str, str] = field(default_factory=dict)
    extras: dict[str, Any] = field(default_factory=dict)
    stream_timestamps_ns: dict[str, int] = field(default_factory=dict)
    per_stream_offset_ms: dict[str, float] = field(default_factory=dict)
    sync_skew_ms: float = 0.0
    sync_mode: str = "physics_lockstep"


class HardwareAdapter(ABC):
    """Abstract interface decoupling edge recording from specific robot/sim hardware."""

    @abstractmethod
    def info(self) -> AdapterInfo:
        """Return static descriptor for this adapter."""

    @abstractmethod
    def open(self) -> None:
        """Acquire underlying resources (idempotent)."""

    @abstractmethod
    def close(self) -> None:
        """Release underlying resources (idempotent)."""

    @abstractmethod
    def probe(self) -> dict[str, Any]:
        """Run a lightweight non-destructive readiness check for preflight."""

    @abstractmethod
    def read_step(self, step_index: int, elapsed_s: float) -> CapturedStep:
        """Sample one synchronized joint + camera step."""

    def set_control_input(self, command: dict[str, Any]) -> None:
        """Apply optional interactive teleoperation targets (no-op by default)."""
        _ = command

    def extra_preflight_checks(self) -> tuple[Any, ...]:
        """Return optional adapter-specific PreflightCheck callables."""
        return ()

    def get_calibration(self) -> dict[str, Any]:
        """Return station camera intrinsics/extrinsics schema v1 dict (uncalibrated by default)."""
        info = self.info()
        return {
            "schema_version": 1,
            "source": "uncalibrated",
            "robot_type": info.robot_type,
            "calibrated_at_iso": "",
            "cameras": {},
        }

    def get_sync_status(self) -> dict[str, Any]:
        """Return live synchronization telemetry descriptor for preflight & UI."""
        mode = "physics_lockstep" if self.info().mode in ("synthetic", "physics_sim") else "polling"
        return {
            "sync_mode": mode,
            "reference_clock": "perf_counter_ns",
            "max_skew_ms": 15.0,
            "last_skew_ms": 0.0,
            "stale_streams": [],
        }
