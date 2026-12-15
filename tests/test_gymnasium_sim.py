"""Tests for GymnasiumSimAdapter (both stubbed and real MuJoCo physics when [sim] is installed)."""

from __future__ import annotations

import sys
import types
from typing import Any

import numpy as np
import pytest

from robocollect.adapters.gymnasium_sim import GymnasiumSimAdapter
from robocollect.adapters.registry import sim_extra_installed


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
        obs = (
            np.linspace(0.0, 0.5, 10, dtype=np.float32)
            + float(action[0]) * 0.1
            + self._step * 0.01
        )
        return obs, 0.0, self._step >= 5, False, {}

    def render(self) -> np.ndarray:
        frame = np.zeros((120, 160, 3), dtype=np.uint8)
        frame[:, :, 1] = min(255, 40 + self._step * 25)
        return frame

    def close(self) -> None:
        self.closed = True


def test_gymnasium_sim_adapter_with_stub(monkeypatch) -> None:
    fake_env = _FakeGymEnv()
    fake_gym = types.SimpleNamespace(make=lambda env_id, render_mode="rgb_array": fake_env)
    monkeypatch.setitem(sys.modules, "gymnasium", fake_gym)

    adapter = GymnasiumSimAdapter(env_id="Reacher-v5", fps=30, width=128, height=96)
    info = adapter.info()
    assert info.adapter_id == "gymnasium_sim"
    assert info.mode == "physics_sim"
    assert "Reacher-v5" in info.env_options
    assert "Pusher-v5" in info.env_options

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


@pytest.mark.parametrize("env_id,exp_state,exp_action", [("Reacher-v5", 10, 2), ("Pusher-v5", 23, 7)])
def test_gymnasium_sim_real_mujoco_physics(env_id: str, exp_state: int, exp_action: int) -> None:
    if not sim_extra_installed():
        pytest.skip("Optional [sim] extra (gymnasium + mujoco) not installed")

    adapter = GymnasiumSimAdapter(env_id=env_id, fps=30, width=256, height=192)
    adapter.open()
    try:
        info = adapter.info()
        assert info.active_env == env_id
        assert info.state_dim == exp_state
        assert info.action_dim == exp_action
        assert adapter.probe()["ok"] is True

        adapter.set_control_input({"dx": 0.7, "dy": -0.5})
        steps = [adapter.read_step(i, i / 30.0) for i in range(12)]
        f0 = steps[0].images["observation.images.cam_sim"]
        f_last = steps[-1].images["observation.images.cam_sim"]
        assert f0.shape == (192, 256, 3)
        assert not np.array_equal(f0, f_last)
        assert np.isfinite(steps[-1].state).all()
    finally:
        adapter.close()
