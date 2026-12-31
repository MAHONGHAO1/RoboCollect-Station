"""W1 acceptance: frame-drop policy (fill small gaps, reject large ones, never break the grid).

Drops are forced deterministically with a tiny writer queue (queue_capacity=4, the minimum) and a
C2 slow-disk delay far above the 33 ms capture period, so the writer falls behind immediately.
Whether a run is "small" or "large" is decided by passing explicit thresholds via the contract
kwargs ``drop_fill_max_ratio`` / ``drop_fill_max_gap`` instead of relying on timing.
"""

from __future__ import annotations

import dataclasses
import time
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq
import pytest
from _acceptance_helpers import (
    STAGING,
    committed_state_digest,
    episodes,
    incident_kinds,
    make_controller,
    parquet_rel,
    quarantine_reports,
    read_jsonl,
    record_episode,
)

from robocollect.engine.config import SessionConfig
from robocollect.engine.session import EdgeSessionController
from robocollect.verify import verify_dataset

SLOW_DISK_MS = 200.0
REJECT_REASON = "frame_drop_threshold_exceeded"
FILL_EVERYTHING = {"drop_fill_max_ratio": 1.0, "drop_fill_max_gap": 10**6}


def _assert_clean(root: Path) -> None:
    report = verify_dataset(root)
    assert report.ok, report.to_dict()
    assert report.warnings == [], report.to_dict()


def _record_with_drops(ctrl: EdgeSessionController, *, seconds: float = 1.0) -> dict[str, Any]:
    """Record while the writer is far slower than capture; preflight must already be valid."""
    ctrl.update_chaos({"c2_slow_disk_ms": SLOW_DISK_MS})
    ctrl.start_recording(task_prompt="w1_drops")
    time.sleep(seconds)
    return ctrl.stop_recording()


def test_session_config_declares_drop_policy_defaults() -> None:
    fields = {f.name: f for f in dataclasses.fields(SessionConfig)}
    assert fields["drop_fill_max_ratio"].default == pytest.approx(0.01)
    assert fields["drop_fill_max_gap"].default == 2


def test_controller_accepts_drop_policy_kwargs(tmp_path: Path) -> None:
    ctrl = make_controller(tmp_path / "ds", drop_fill_max_ratio=0.2, drop_fill_max_gap=5)
    ctrl.shutdown()


def test_no_drops_commits_normally(tmp_path: Path) -> None:
    root = tmp_path / "ds"
    ctrl = make_controller(root)
    try:
        res = record_episode(ctrl, seconds=0.6, task="w1_clean")
        assert res.get("ok"), res
        tele = ctrl.snapshot()["telemetry"]
        receipt = res["receipt"]
        assert tele["frames_dropped"] == 0
        assert receipt.get("dropped_frames", 0) == 0
        assert receipt.get("filled_frames", []) == []
        assert receipt["length"] == tele["frames_captured"]
        assert ctrl.state.value == "ARMED"
    finally:
        ctrl.shutdown()
    _assert_clean(root)


def test_drops_within_thresholds_are_filled(tmp_path: Path) -> None:
    root = tmp_path / "ds"
    ctrl = make_controller(root, queue_capacity=4, **FILL_EVERYTHING)
    try:
        assert ctrl.run_preflight().passed
        res = _record_with_drops(ctrl, seconds=1.0)
        assert res.get("ok"), res
        receipt = res["receipt"]
        tele = ctrl.snapshot()["telemetry"]
    finally:
        ctrl.shutdown()

    captured = int(tele["frames_captured"])
    filled = receipt["filled_frames"]
    dropped = receipt["dropped_frames"]
    assert tele["frames_dropped"] > 0, "test setup failed to force any drop"
    assert dropped == tele["frames_dropped"]
    assert isinstance(filled, list) and filled == sorted(set(filled))
    assert len(filled) == dropped
    assert receipt["length"] == captured, "episode must have exactly captured_steps rows"
    assert all(0 <= f < captured for f in filled)

    # Parquet: every step slot present on the 1/fps grid; filled slots copy the previous step.
    table = pq.read_table(root / parquet_rel(0))
    assert table.num_rows == captured
    ts = np.asarray(table.column("timestamp").to_numpy(), dtype=np.float64)
    assert np.allclose(ts, np.arange(captured) / 30.0, atol=1e-4)
    state = np.asarray(table.column("observation.state").to_pylist(), dtype=np.float32)
    action = np.asarray(table.column("action").to_pylist(), dtype=np.float32)
    filled_set = set(filled)
    real = [i for i in range(captured) if i not in filled_set]
    assert real, "at least one real step must be written"
    for f in filled:
        src = f - 1 if f > 0 else real[0]
        assert np.array_equal(state[f], state[src]), f
        assert np.array_equal(action[f], action[src]), f
    for a, b in zip(real, real[1:], strict=False):
        if b == a + 1:
            assert not np.array_equal(state[a], state[b]), "real steps should differ"

    audit = [r for r in read_jsonl(root / "meta" / "sync_audit.jsonl") if r["episode_index"] == 0]
    assert len(audit) == 1
    assert audit[0]["filled_frames"] == filled
    assert audit[0]["dropped_frames"] == dropped
    _assert_clean(root)


@pytest.mark.parametrize(
    ("ratio", "gap", "rerecord"),
    [
        pytest.param(0.01, 2, True, id="defaults"),
        pytest.param(1.0, 0, False, id="gap_limit_only"),
        pytest.param(0.0, 10**6, False, id="ratio_limit_only"),
    ],
)
def test_drops_beyond_thresholds_are_rejected(
    tmp_path: Path, ratio: float, gap: int, rerecord: bool
) -> None:
    root = tmp_path / "ds"
    ctrl = make_controller(
        root, queue_capacity=8, drop_fill_max_ratio=ratio, drop_fill_max_gap=gap
    )
    try:
        first = record_episode(ctrl, seconds=0.3, task="w1_baseline")
        assert first.get("ok"), first
        before = committed_state_digest(root)
        q_before = len(quarantine_reports(root))

        res = _record_with_drops(ctrl, seconds=1.0)
        assert res.get("ok") is False, res
        assert res.get("reason") == REJECT_REASON, res
        assert int(res["dropped_frames"]) > 0
        assert int(res["captured_frames"]) >= int(res["dropped_frames"])
        assert ctrl.state.value == "ARMED"
        assert "frame_drop_rejected" in incident_kinds(ctrl)

        assert committed_state_digest(root) == before, "rejected episode must not touch dataset"
        reports = quarantine_reports(root)
        assert len(reports) == q_before + 1
        assert any(r.get("reason") == REJECT_REASON for r in reports), reports
        staging = root / STAGING
        assert not staging.is_dir() or not any(staging.iterdir())
        _assert_clean(root)

        if rerecord:
            # Preflight stays valid: the next episode starts without re-running it.
            ctrl.update_chaos({"c2_slow_disk_ms": 0.0})
            again = record_episode(ctrl, seconds=0.3, task="w1_after_reject", preflight=False)
            assert again.get("ok"), again
            assert again["receipt"]["episode_index"] == 1
            assert [e["episode_index"] for e in episodes(root)] == [0, 1]
            _assert_clean(root)
    finally:
        ctrl.shutdown()
