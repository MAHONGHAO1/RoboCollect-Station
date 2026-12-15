"""Zero-dependency synthetic bimanual 12-DOF rig with fast NumPy camera rendering."""

from __future__ import annotations

import math
import time
from typing import Any

import numpy as np

from .protocol import AdapterInfo, CameraSpec, CapturedStep, HardwareAdapter

DEFAULT_JOINT_NAMES: tuple[str, ...] = (
    "left_shoulder_pan",
    "left_shoulder_lift",
    "left_elbow_flex",
    "left_wrist_flex",
    "left_wrist_roll",
    "left_gripper",
    "right_shoulder_pan",
    "right_shoulder_lift",
    "right_elbow_flex",
    "right_wrist_flex",
    "right_wrist_roll",
    "right_gripper",
)

_FREQS = np.array([0.45, 0.35, 0.55, 0.40, 0.60, 0.30, 0.42, 0.38, 0.50, 0.44, 0.58, 0.32])
_PHASES = np.array([0.0, 0.6, 1.2, 1.8, 2.4, 0.3, 1.5, 2.1, 0.9, 2.7, 0.4, 1.9])
_AMPS = np.array([0.55, 0.40, 0.65, 0.45, 0.50, 0.35, 0.55, 0.40, 0.65, 0.45, 0.50, 0.35])


def _make_backdrop(height: int, width: int, accent_rgb: tuple[int, int, int]) -> np.ndarray:
    """Build a crisp grid backdrop once per session to keep per-frame CPU minimal."""
    canvas = np.zeros((height, width, 3), dtype=np.uint8)
    canvas[:, :, 0] = 16
    canvas[:, :, 1] = 22
    canvas[:, :, 2] = 34
    step = max(24, min(height, width) // 10)
    canvas[::step, :, :] = (28, 38, 56)
    canvas[:, ::step, :] = (28, 38, 56)
    bar_h = max(6, height // 40)
    canvas[:bar_h, :, :] = accent_rgb
    return canvas


def _draw_box(
    frame: np.ndarray,
    cx: int,
    cy: int,
    half_w: int,
    half_h: int,
    color: tuple[int, int, int],
) -> None:
    """Draw a clamped filled rectangle directly in NumPy."""
    h, w, _ = frame.shape
    x0 = max(0, cx - half_w)
    x1 = min(w, cx + half_w)
    y0 = max(0, cy - half_h)
    y1 = min(h, cy + half_h)
    if x1 > x0 and y1 > y0:
        frame[y0:y1, x0:x1] = color


class SyntheticRigAdapter(HardwareAdapter):
    """Lightweight synthetic bimanual robot + dual RGB camera rig.

    Generates smooth, continuous joint trajectories and dynamic non-static visual
    frames without external hardware or heavy rendering dependencies.
    """

    def __init__(
        self,
        *,
        fps: int = 30,
        width: int = 640,
        height: int = 480,
        seed: int = 42,
    ) -> None:
        self._fps = int(fps)
        self._width = int(width)
        self._height = int(height)
        self._seed = int(seed)
        self._opened = False
        self._target_bias = np.zeros(2, dtype=np.float32)
        self._backdrops: dict[str, np.ndarray] = {}
        self._cameras = (
            CameraSpec("observation.images.cam_top", self._width, self._height, self._fps),
            CameraSpec("observation.images.cam_wrist", self._width, self._height, self._fps),
        )

    def info(self) -> AdapterInfo:
        return AdapterInfo(
            adapter_id="synthetic",
            label="Synthetic Bimanual Rig (Zero-Dep)",
            robot_type="bimanual_synth_12dof",
            fps=self._fps,
            state_dim=len(DEFAULT_JOINT_NAMES),
            action_dim=len(DEFAULT_JOINT_NAMES),
            joint_names=DEFAULT_JOINT_NAMES,
            cameras=self._cameras,
            mode="synthetic",
            available=True,
        )

    def open(self) -> None:
        if self._opened:
            return
        self._backdrops = {
            "observation.images.cam_top": _make_backdrop(self._height, self._width, (67, 56, 202)),
            "observation.images.cam_wrist": _make_backdrop(
                self._height, self._width, (21, 128, 61)
            ),
        }
        self._opened = True

    def close(self) -> None:
        self._opened = False
        self._backdrops.clear()

    def set_control_input(self, command: dict[str, float]) -> None:
        dx = float(command.get("dx", 0.0))
        dy = float(command.get("dy", 0.0))
        self._target_bias[0] = float(np.clip(self._target_bias[0] + dx * 0.08, -0.5, 0.5))
        self._target_bias[1] = float(np.clip(self._target_bias[1] + dy * 0.08, -0.5, 0.5))

    def probe(self) -> dict[str, Any]:
        if not self._opened:
            self.open()
        t0 = time.perf_counter()
        sample = self.read_step(0, 0.0)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        return {
            "ok": True,
            "adapter_id": "synthetic",
            "sample_ms": round(elapsed_ms, 3),
            "cameras_ready": list(sample.images.keys()),
            "state_shape": list(sample.state.shape),
        }

    def _kinematics(self, t_sec: float) -> np.ndarray:
        phase_shift = (self._seed % 17) * 0.13
        vec = _AMPS * np.sin(2.0 * math.pi * _FREQS * t_sec + _PHASES + phase_shift)
        vec[0] += float(self._target_bias[0])
        vec[1] += float(self._target_bias[1])
        vec[5] = 0.5 + 0.45 * math.sin(2.0 * math.pi * 0.30 * t_sec + phase_shift)
        vec[11] = 0.5 + 0.45 * math.cos(2.0 * math.pi * 0.32 * t_sec + phase_shift)
        return vec.astype(np.float32)

    def _render_cam(
        self,
        cam_key: str,
        step_index: int,
        state: np.ndarray,
        elapsed_s: float,
    ) -> np.ndarray:
        frame = self._backdrops[cam_key].copy()
        h, w, _ = frame.shape
        is_top = cam_key.endswith("cam_top")

        # Animated arm end-effectors moving continuously with joint state
        lx = int(w * (0.30 + 0.14 * math.sin(float(state[0]) * 1.8)))
        ly = int(h * (0.50 + 0.22 * math.cos(float(state[1]) * 1.8)))
        rx = int(w * (0.70 + 0.14 * math.sin(float(state[6]) * 1.8)))
        ry = int(h * (0.50 + 0.22 * math.cos(float(state[7]) * 1.8)))

        if is_top:
            _draw_box(frame, lx, ly, max(10, w // 28), max(10, h // 22), (129, 140, 248))
            _draw_box(frame, rx, ry, max(10, w // 28), max(10, h // 22), (52, 211, 153))
            tx = int(w * (0.50 + 0.18 * math.sin(elapsed_s * 1.2)))
            ty = int(h * (0.50 + 0.16 * math.cos(elapsed_s * 0.9)))
            _draw_box(frame, tx, ty, max(8, w // 36), max(8, h // 28), (251, 191, 36))
        else:
            cx = int(w * (0.50 + 0.25 * math.sin(float(state[2]) * 1.5)))
            cy = int(h * (0.50 + 0.22 * math.sin(float(state[8]) * 1.5)))
            grip_gap = int(max(6, (w // 18) * (0.35 + float(state[5]))))
            _draw_box(frame, cx - grip_gap, cy, max(6, w // 45), max(18, h // 12), (56, 189, 248))
            _draw_box(frame, cx + grip_gap, cy, max(6, w // 45), max(18, h // 12), (56, 189, 248))
            _draw_box(frame, cx, cy, max(7, w // 42), max(7, h // 32), (244, 114, 182))

        # Progress telemetry bar + frame-parity marker for visual sync verification
        bar_y = h - max(10, h // 28)
        progress_w = max(4, int(((step_index % max(1, self._fps * 10)) / (self._fps * 10)) * w))
        frame[bar_y : h - 2, :progress_w] = (99, 102, 241) if is_top else (16, 185, 129)
        pulse_x = (step_index * max(4, w // 60)) % max(1, w - 12)
        frame[bar_y - 6 : bar_y - 1, pulse_x : pulse_x + 12] = (248, 250, 252)
        return frame

    def read_step(self, step_index: int, elapsed_s: float) -> CapturedStep:
        if not self._opened:
            self.open()
        dt = 1.0 / float(self._fps)
        state = self._kinematics(elapsed_s)
        action = self._kinematics(elapsed_s + dt)
        images = {
            cam.key: self._render_cam(cam.key, step_index, state, elapsed_s)
            for cam in self._cameras
        }
        return CapturedStep(
            seq=step_index,
            timestamp_s=round(elapsed_s, 6),
            monotonic_ns=time.monotonic_ns(),
            state=state,
            action=action,
            images=images,
            camera_status={cam.key: "ok" for cam in self._cameras},
        )
