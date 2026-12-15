"""Tests for optional GymnasiumSimAdapter (works both with and without [sim] extra installed)."""

from __future__ import annotations

import sys
import types
from typing import Any

import numpy as np

from robocollect.adapters.gymnasium_sim import GymnasiumSimAdapter


class _FakeSpace:
    def __init__(self, shape: tuple[int, ...]) -> None:
        self.shape = shape


class _FakeGymEnv:
    def __init__(self) -> None:
        self.action_space = _FakeSpace((2,))
        self._step = 0
        self.closed = False

    def reset(self, seed: int | None = None) -> tuple[np.ndarray, dict[str, Any]]:
        _ = seed
        self._step = 0
        return np.zeros(10, dtype=np.float32), {}

    def step(self, action: np.ndarray) -> tuple[np.ndarray, float, bool, bool, dict[str, Any]]:
        self._step += 1
        obs = np.linspace(0.0, 0.5, 10, dtype=np.float32) + float(action[0]) * 0.1 + self._step * 0.01
        return obs, 0.0, self._step >= 5, False, {}

    def render(self) -> np.ndarray:
        frame = np.zeros((120, 160, 3), dtype=np.uint8)
        frame[:, :, 1] = min(255, 40 + self._step * 25)
        return frame

    def close(self) -> None:
        self.closed = True


def test_gymnasium_sim_adapter_with_stub(monkeypatch) -> None:
    fake_gym = types.ModuleType("gymnasium")
    fake_env = _FakeGymEnv()
    fake_gym.make = lambda env_id, render_mode="rgb_array": fake_env  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "gymnasium", fake_gym)

    adapter = GymnasiumSimAdapter(env_id="Reacher-v5", fps=30, width=128, height=96)
    info = adapter.info()
    assert info.adapter_id == "gymnasium_sim"
    assert info.mode == "physics_sim"

    probe = adapter.probe()
    assert probe["ok"] is True

    adapter.set_control_input({"dx": 0.8, "dy": -0.4})
    steps = [adapter.read_step(i, i / 30.0) for i in range(7)]
    assert len(steps) == 7
    assert steps[0].images["observation.images.cam_sim"].shape == (96, 128, 3)
    assert steps[0].action.shape == (2,)
    assert steps[0].state.shape == (10,)

    adapter.close()
    assert fake_env.closed is True
