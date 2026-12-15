"""Built-in edge chaos hooks (C1-C5) composed cleanly via FaultPipeline."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from ..adapters.protocol import CapturedStep
from .protocol import FaultHook, FaultPipeline, FaultStepOutcome


@dataclass
class ChaosConfig:
    """Hot-toggleable chaos parameters exposed to CLI, Web UI, and CI verification."""

    c1_camera_drop_s: float = 0.0
    c2_slow_disk_ms: float = 0.0
    c3_kill_writer_after_frames: int = 0
    c4_preflight_disk_low: bool = False
    c4_preflight_encoder_fail: bool = False
    c5_timestamp_spike: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "c1_camera_drop_s": self.c1_camera_drop_s,
            "c2_slow_disk_ms": self.c2_slow_disk_ms,
            "c3_kill_writer_after_frames": self.c3_kill_writer_after_frames,
            "c4_preflight_disk_low": self.c4_preflight_disk_low,
            "c4_preflight_encoder_fail": self.c4_preflight_encoder_fail,
            "c5_timestamp_spike": self.c5_timestamp_spike,
        }

    def update(self, patch: dict[str, Any]) -> None:
        updaters = {
            "c1_camera_drop_s": lambda v: max(0.0, float(v)),
            "c2_slow_disk_ms": lambda v: max(0.0, float(v)),
            "c3_kill_writer_after_frames": lambda v: max(0, int(v)),
            "c4_preflight_disk_low": bool,
            "c4_preflight_encoder_fail": bool,
            "c5_timestamp_spike": bool,
        }
        for key, converter in updaters.items():
            if key in patch:
                setattr(self, key, converter(patch[key]))


class CameraDropoutHook(FaultHook):
    """C1: simulates transient camera stream disconnection and self-recovery."""

    def __init__(self, config: ChaosConfig) -> None:
        self._cfg = config
        self._drop_until = 0.0
        self._armed = False

    def on_run_start(self) -> None:
        self._drop_until = 0.0
        self._armed = self._cfg.c1_camera_drop_s > 0.0

    def trigger_live(self) -> None:
        if self._cfg.c1_camera_drop_s > 0.0:
            self._drop_until = time.monotonic() + self._cfg.c1_camera_drop_s
            self._armed = False

    def on_step(self, step: CapturedStep, step_index: int, outcome: FaultStepOutcome) -> None:
        now = time.monotonic()
        if self._armed and step_index >= 5:
            self._armed = False
            self._drop_until = now + self._cfg.c1_camera_drop_s
            outcome.incidents.append(
                ("chaos_c1", f"Injected camera dropout ({self._cfg.c1_camera_drop_s:.1f}s)")
            )
        if self._drop_until > now:
            if step.camera_status:
                last_cam = list(step.camera_status.keys())[-1]
                step.camera_status[last_cam] = "disconnected"
            outcome.camera_dropped = True


class WriterKillHook(FaultHook):
    """C3: schedules hard subprocess kill after N captured frames."""

    def __init__(self, config: ChaosConfig) -> None:
        self._cfg = config

    def on_step(self, step: CapturedStep, step_index: int, outcome: FaultStepOutcome) -> None:
        _ = step
        limit = self._cfg.c3_kill_writer_after_frames
        if limit > 0 and step_index >= limit:
            outcome.kill_writer_now = True
            outcome.incidents.append(
                ("chaos_c3", f"Auto-triggered C3 SIGKILL after {step_index} frames")
            )


class PreflightBlockHook(FaultHook):
    """C4: injects deterministic low-disk or encoder failure during preflight."""

    def __init__(self, config: ChaosConfig) -> None:
        self._cfg = config

    def preflight_flags(self) -> dict[str, bool]:
        return {
            "inject_disk_low": self._cfg.c4_preflight_disk_low,
            "inject_encoder_fail": self._cfg.c4_preflight_encoder_fail,
        }


class TimestampSpikeHook(FaultHook):
    """C5: injects an intentional +0.45s gap and joint spike for downstream RoboData QC demos."""

    def __init__(self, config: ChaosConfig) -> None:
        self._cfg = config
        self._injected = False

    def on_run_start(self) -> None:
        self._injected = False

    def on_step(self, step: CapturedStep, step_index: int, outcome: FaultStepOutcome) -> None:
        if self._cfg.c5_timestamp_spike and not self._injected and step_index == 10:
            self._injected = True
            step.timestamp_s = round(step.timestamp_s + 0.45, 6)
            step.state = step.state.copy()
            step.state[0] = float(step.state[0] + 15.0)
            if step.state.shape[0] > 1:
                step.state[1] = float(step.state[1] - 15.0)
            outcome.timestamp_shift_s = 0.45
            outcome.incidents.append(
                (
                    "chaos_c5",
                    "Injected intentional +0.45s timestamp jump & joint spike for RoboData QC",
                )
            )


def build_default_fault_pipeline(config: ChaosConfig) -> tuple[FaultPipeline, CameraDropoutHook]:
    """Build standard C1-C5 fault pipeline backed by ChaosConfig."""
    c1_hook = CameraDropoutHook(config)
    pipeline = FaultPipeline(
        [
            c1_hook,
            WriterKillHook(config),
            PreflightBlockHook(config),
            TimestampSpikeHook(config),
        ]
    )
    return pipeline, c1_hook
