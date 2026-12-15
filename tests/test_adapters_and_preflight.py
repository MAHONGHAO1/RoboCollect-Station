"""Unit tests for adapters, preflight gate invariants, state machine, and version lock."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import tomllib

from robocollect.adapters.registry import create_adapter, list_adapters
from robocollect.adapters.synthetic import SyntheticRigAdapter
from robocollect.engine.state_machine import InvalidStateError, SessionState, SessionStateMachine
from robocollect.preflight import compute_config_fingerprint, run_preflight
from robocollect.version import APP_VERSION


def test_version_matches_pyproject() -> None:
    pyproject = Path(__file__).resolve().parents[1] / "pyproject.toml"
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    assert data["project"]["version"] == APP_VERSION


def test_synthetic_adapter_smooth_kinematics_and_motion() -> None:
    adapter = SyntheticRigAdapter(fps=30, width=160, height=120, seed=7)
    adapter.open()
    try:
        info = adapter.info()
        assert info.available is True
        assert info.state_dim == 12
        assert len(info.cameras) == 2

        probe = adapter.probe()
        assert probe["ok"] is True

        adapter.set_control_input({"dx": 1.0, "dy": -0.5})
        steps = [adapter.read_step(i, i / 30.0) for i in range(40)]
        states = np.stack([s.state for s in steps], axis=0)
        assert np.isfinite(states).all()
        assert float(np.std(states)) > 0.05
        max_step = float(np.max(np.abs(np.diff(states, axis=0))))
        assert max_step < 0.25

        # Frames must visually evolve (not frozen static frames)
        f0 = steps[0].images["observation.images.cam_top"]
        f15 = steps[15].images["observation.images.cam_top"]
        assert f0.shape == (120, 160, 3)
        assert not np.array_equal(f0, f15)
    finally:
        adapter.close()


def test_adapter_registry_lists_all_and_rejects_unknown() -> None:
    descriptors = list_adapters(fps=30)
    ids = {d.adapter_id for d in descriptors}
    assert {"synthetic", "webcam", "gymnasium_sim"}.issubset(ids)
    synth = create_adapter("synthetic", fps=20, width=160, height=120)
    assert synth.info().fps == 20
    with pytest.raises(ValueError):
        create_adapter("nonexistent_robot")


def test_preflight_passes_and_blocks_injected_faults(tmp_path: Path) -> None:
    adapter = SyntheticRigAdapter(fps=30, width=160, height=120)
    adapter.open()
    try:
        ok_rep = run_preflight(adapter, output_dir=tmp_path / "ok")
        assert ok_rep.passed is True
        assert len(ok_rep.checks) == 6
        assert ok_rep.to_dict()["failed_ids"] == []

        disk_fail = run_preflight(
            adapter, output_dir=tmp_path / "low", inject_disk_low=True
        )
        assert disk_fail.passed is False
        assert "disk_headroom" in disk_fail.to_dict()["failed_ids"]

        enc_fail = run_preflight(
            adapter, output_dir=tmp_path / "enc", inject_encoder_fail=True
        )
        assert enc_fail.passed is False
        assert "video_encoder_ready" in enc_fail.to_dict()["failed_ids"]
    finally:
        adapter.close()


def test_state_machine_enforces_preflight_and_fingerprint(tmp_path: Path) -> None:
    sm = SessionStateMachine()
    assert sm.state == SessionState.IDLE
    with pytest.raises(InvalidStateError):
        sm.assert_can_start_recording("fp_any")

    adapter = SyntheticRigAdapter(fps=30, width=160, height=120)
    adapter.open()
    try:
        sm.transition(SessionState.PREFLIGHT, reason="test")
        rep = run_preflight(adapter, output_dir=tmp_path)
        assert sm.record_preflight_result(rep) == SessionState.ARMED

        fp_same = compute_config_fingerprint(
            adapter_id="synthetic",
            fps=30,
            output_dir=tmp_path,
            camera_keys=tuple(c.key for c in adapter.info().cameras),
        )
        sm.assert_can_start_recording(fp_same)

        # Changing fingerprint must invalidate ARMED state and block start
        with pytest.raises(InvalidStateError):
            sm.assert_can_start_recording("different_fingerprint")
        assert sm.state == SessionState.IDLE
    finally:
        adapter.close()
