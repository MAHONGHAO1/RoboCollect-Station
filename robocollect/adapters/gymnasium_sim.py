"""Optional Gymnasium MuJoCo robotic-arm adapter ([sim] extra, lazily imported)."""

from __future__ import annotations

import math
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import numpy as np
from PIL import Image

from .protocol import AdapterInfo, CameraSpec, CapturedStep, HardwareAdapter

SUPPORTED_ENVS: tuple[str, ...] = ("Reacher-v5", "Pusher-v5")


class GymnasiumSimAdapter(HardwareAdapter):
    """Headless physics-simulated robotic arm adapter powered by gymnasium[mujoco].

    All Gymnasium / MuJoCo OpenGL calls are pinned to a single dedicated worker thread
    so HTTP handlers, WebSocket preview loops, and capture threads never touch a GLFW/WGL
    context from foreign OS threads.
    """

    def __init__(
        self,
        *,
        env_id: str = "Reacher-v5",
        fps: int = 30,
        width: int = 480,
        height: int = 480,
    ) -> None:
        self._env_id = env_id if env_id in SUPPORTED_ENVS else "Reacher-v5"
        self._fps = int(fps)
        self._width = int(width)
        self._height = int(height)
        self._env: Any = None
        self._executor: ThreadPoolExecutor | None = None
        self._headless_gl_fallback = False
        self._manual_cmd = np.zeros(2, dtype=np.float32)
        self._manual_decay_steps = 0
        self._cameras = (
            CameraSpec("observation.images.cam_sim", self._width, self._height, self._fps),
        )
        self._state_dim = 10 if self._env_id == "Reacher-v5" else 23
        self._action_dim = 2 if self._env_id == "Reacher-v5" else 7

    def _ensure_executor(self) -> ThreadPoolExecutor:
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mujoco-gl")
        return self._executor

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
            env_options=SUPPORTED_ENVS,
            active_env=self._env_id,
        )

    def _open_on_gl_thread(self) -> None:
        if self._env is not None:
            return
        import gymnasium as gym

        try:
            self._env = gym.make(self._env_id, render_mode="rgb_array", max_episode_steps=10000)
        except TypeError:
            self._env = gym.make(self._env_id, render_mode="rgb_array")
        obs, _ = self._env.reset(seed=42)
        obs_arr = np.asarray(obs, dtype=np.float32).reshape(-1)
        self._state_dim = int(obs_arr.shape[0])
        self._action_dim = int(np.prod(self._env.action_space.shape))
        # Warm up offscreen OpenGL context on this pinned thread; on macOS, gymnasium's
        # OffScreenViewer calls GLFW/Cocoa which deadlocks off the main thread, and GPU-less
        # Windows Server hosts lack OpenGL 2.0 FBOs (gladLoadGL). Fall back cleanly there.
        if sys.platform == "darwin" and threading.current_thread() is not threading.main_thread():
            self._headless_gl_fallback = True
            return
        try:
            self._env.render()
            self._headless_gl_fallback = False
        except Exception:
            self._headless_gl_fallback = True

    def open(self) -> None:
        self._ensure_executor().submit(self._open_on_gl_thread).result()

    def _close_on_gl_thread(self) -> None:
        if self._env is not None:
            self._env.close()
            self._env = None

    def close(self) -> None:
        executor = self._executor
        if executor is None:
            return
        try:
            executor.submit(self._close_on_gl_thread).result(timeout=5.0)
        finally:
            self._executor = None
            executor.shutdown(wait=True)

    def set_control_input(self, command: dict[str, float]) -> None:
        dx = float(np.clip(command.get("dx", 0.0), -1.0, 1.0))
        dy = float(np.clip(command.get("dy", 0.0), -1.0, 1.0))
        self._manual_cmd[0] = dx
        self._manual_cmd[1] = dy
        self._manual_decay_steps = 12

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
        if self._manual_decay_steps > 0:
            gain = float(self._manual_decay_steps) / 12.0
            action[0] = float(np.clip(self._manual_cmd[0] * 0.75 * gain, -1.0, 1.0))
            if self._action_dim > 1:
                action[1] = float(np.clip(self._manual_cmd[1] * 0.75 * gain, -1.0, 1.0))
            self._manual_decay_steps -= 1
        return action

    def _render_rgb(self, state: np.ndarray) -> np.ndarray:
        if self._headless_gl_fallback:
            img = np.full((self._height, self._width, 3), (12, 16, 24), dtype=np.uint8)
            img[::24, :, :] = (24, 32, 46)
            img[:, ::24, :] = (24, 32, 46)
            sx = float(state[0]) if state.size > 0 else 0.0
            sy = float(state[1]) if state.size > 1 else 0.0
            cx = int(np.clip((sx * 0.35 + 0.5) * (self._width - 16) + 8, 6, self._width - 7))
            cy = int(np.clip((sy * 0.35 + 0.5) * (self._height - 16) + 8, 6, self._height - 7))
            img[cy - 5 : cy + 6, cx - 5 : cx + 6] = (56, 189, 248)
            return img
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

    def _step_on_gl_thread(self, step_index: int, elapsed_s: float) -> CapturedStep:
        if self._env is None:
            self._open_on_gl_thread()
        action = self._compute_action(elapsed_s)
        obs, _reward, terminated, truncated, _info = self._env.step(action)
        if terminated or truncated:
            obs, _ = self._env.reset()
        state = np.asarray(obs, dtype=np.float32).reshape(-1)
        rgb = self._render_rgb(state)
        return CapturedStep(
            seq=step_index,
            timestamp_s=round(elapsed_s, 6),
            monotonic_ns=time.perf_counter_ns(),
            state=state,
            action=action,
            images={"observation.images.cam_sim": rgb},
            camera_status={"observation.images.cam_sim": "ok"},
        )

    def read_step(self, step_index: int, elapsed_s: float) -> CapturedStep:
        fut = self._ensure_executor().submit(self._step_on_gl_thread, step_index, elapsed_s)
        return fut.result()
