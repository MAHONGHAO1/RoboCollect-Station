"""Optional Gymnasium MuJoCo robotic-arm adapter ([sim] extra, lazily imported)."""

from __future__ import annotations

import math
import time
from typing import Any

import numpy as np
from PIL import Image

from .protocol import AdapterInfo, CameraSpec, CapturedStep, HardwareAdapter


class GymnasiumSimAdapter(HardwareAdapter):
    """Headless physics-simulated robotic arm adapter powered by gymnasium[mujoco]."""

    def __init__(
        self,
        *,
        env_id: str = "Reacher-v5",
        fps: int = 30,
        width: int = 480,
        height: int = 480,
    ) -> None:
        self._env_id = env_id
        self._fps = int(fps)
        self._width = int(width)
        self._height = int(height)
        self._env: Any = None
        self._last_obs: np.ndarray | None = None
        self._manual_cmd = np.zeros(2, dtype=np.float32)
        self._cameras = (
            CameraSpec("observation.images.cam_sim", self._width, self._height, self._fps),
        )
        self._state_dim = 10 if env_id.startswith("Reacher") else 23
        self._action_dim = 2 if env_id.startswith("Reacher") else 7

    def info(self) -> AdapterInfo:
        joint_names = tuple(f"sim_obs_{i}" for i in range(self._state_dim))
        return AdapterInfo(
            adapter_id="gymnasium_sim",
            label=f"Gymnasium MuJoCo ({self._env_id})",
            robot_type=f"mujoco_{self._env_id.lower().replace('-', '_')}",
            fps=self._fps,
            state_dim=self._state_dim,
            action_dim=self._action_dim,
            joint_names=joint_names,
            cameras=self._cameras,
            mode="physics_sim",
            available=True,
        )

    def open(self) -> None:
        if self._env is not None:
            return
        import gymnasium as gym

        self._env = gym.make(self._env_id, render_mode="rgb_array")
        obs, _ = self._env.reset(seed=42)
        self._last_obs = np.asarray(obs, dtype=np.float32).reshape(-1)
        self._state_dim = int(self._last_obs.shape[0])
        self._action_dim = int(np.prod(self._env.action_space.shape))

    def close(self) -> None:
        if self._env is not None:
            self._env.close()
            self._env = None
            self._last_obs = None

    def set_control_input(self, command: dict[str, float]) -> None:
        self._manual_cmd[0] = float(np.clip(command.get("dx", 0.0), -1.0, 1.0))
        self._manual_cmd[1] = float(np.clip(command.get("dy", 0.0), -1.0, 1.0))

    def probe(self) -> dict[str, Any]:
        try:
            self.open()
            t0 = time.perf_counter()
            step = self.read_step(0, 0.0)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return {
                "ok": True,
                "adapter_id": "gymnasium_sim",
                "env_id": self._env_id,
                "sample_ms": round(elapsed_ms, 3),
                "cameras_ready": list(step.images.keys()),
                "state_shape": list(step.state.shape),
            }
        except Exception as exc:
            return {"ok": False, "adapter_id": "gymnasium_sim", "error": str(exc)}

    def _compute_action(self, elapsed_s: float) -> np.ndarray:
        action = np.zeros(self._action_dim, dtype=np.float32)
        for i in range(self._action_dim):
            action[i] = 0.25 * math.sin(1.4 * elapsed_s + i * 0.7)
        if np.linalg.norm(self._manual_cmd) > 1e-4:
            action[0] = float(self._manual_cmd[0] * 0.6)
            if self._action_dim > 1:
                action[1] = float(self._manual_cmd[1] * 0.6)
        return action

    def _render_rgb(self) -> np.ndarray:
        raw = self._env.render()
        if raw is None:
            return np.zeros((self._height, self._width, 3), dtype=np.uint8)
        frame = np.asarray(raw, dtype=np.uint8)
        if frame.shape[0] != self._height or frame.shape[1] != self._width:
            pil = Image.fromarray(frame).resize(
                (self._width, self._height), Image.Resampling.BILINEAR
            )
            frame = np.asarray(pil, dtype=np.uint8)
        return frame

    def read_step(self, step_index: int, elapsed_s: float) -> CapturedStep:
        if self._env is None:
            self.open()
        action = self._compute_action(elapsed_s)
        obs, _reward, terminated, truncated, _info = self._env.step(action)
        if terminated or truncated:
            obs, _ = self._env.reset()
        state = np.asarray(obs, dtype=np.float32).reshape(-1)
        self._last_obs = state
        rgb = self._render_rgb()
        return CapturedStep(
            seq=step_index,
            timestamp_s=round(elapsed_s, 6),
            monotonic_ns=time.perf_counter_ns(),
            state=state,
            action=action,
            images={"observation.images.cam_sim": rgb},
            camera_status={"observation.images.cam_sim": "ok"},
        )
