"""W2 acceptance: crash-safe commit protocol, roll-forward recovery, orphan sweep, manifest.

Crashes are injected through the contract hook: the writer process calls ``os._exit(137)``
immediately BEFORE executing the substep named in ``ROBOCOLLECT_CRASH_AT_COMMIT_STEP`` (or after
``ROBOCOLLECT_CRASH_AFTER_MOVES`` file moves inside ``move_files``). Spawned writers inherit
``os.environ``, so the variable is set in this process around ``start_recording``.

Outcome rule (crash at substep S means every substep before S completed, S did not run):
the crashed episode is present after recovery iff ``wal_committing`` completed, i.e. iff S comes
strictly after ``wal_committing``.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from _acceptance_helpers import (
    CAMERAS,
    QUARANTINE,
    STAGING,
    copy_dataset,
    episode_rels,
    episodes,
    make_controller,
    parquet_rel,
    read_json,
    record_episode,
    rewrite_parquet,
    sha256,
    tree_digest,
    video_rel,
)

from robocollect.engine.session import EdgeSessionController
from robocollect.verify import verify_dataset

COMMIT_STEPS = (
    "fsync_staging",
    "wal_committing",
    "move_files",
    "write_meta",
    "wal_committed",
    "cleanup",
)
CRASH_STEP_ENV = "ROBOCOLLECT_CRASH_AT_COMMIT_STEP"
CRASH_MOVES_ENV = "ROBOCOLLECT_CRASH_AFTER_MOVES"


def _present_after_recovery(step: str) -> bool:
    return COMMIT_STEPS.index(step) > COMMIT_STEPS.index("wal_committing")


def _wal_status_ok(step: str, status: object) -> bool:
    idx = COMMIT_STEPS.index(step)
    if idx <= COMMIT_STEPS.index("wal_committing"):
        return status not in ("committing", "committed")  # still a writing-phase WAL
    if idx <= COMMIT_STEPS.index("wal_committed"):
        return status == "committing"
    return status == "committed"


def _assert_clean(root: Path) -> None:
    report = verify_dataset(root)
    assert report.ok, report.to_dict()
    assert report.warnings == [], report.to_dict()


@pytest.fixture(scope="module")
def baseline(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A dataset with exactly one committed episode (episode 0)."""
    root = tmp_path_factory.mktemp("w2_baseline") / "ds"
    ctrl = make_controller(root)
    try:
        res = record_episode(ctrl, seconds=0.3, task="w2_baseline")
        assert res.get("ok"), res
    finally:
        ctrl.shutdown()
    _assert_clean(root)
    return root


@pytest.fixture()
def ds(baseline: Path, tmp_path: Path) -> Path:
    return copy_dataset(baseline, tmp_path / "ds")


def _crash_one_episode(
    ctrl: EdgeSessionController, monkeypatch: pytest.MonkeyPatch, env: dict[str, str]
) -> tuple[str, dict[str, Any]]:
    assert ctrl.run_preflight().passed
    with monkeypatch.context() as mp:
        for key, value in env.items():
            mp.setenv(key, value)
        started = ctrl.start_recording(task_prompt="w2_crashed")
        time.sleep(0.3)
        result = ctrl.stop_recording()
    return str(started["run_id"]), result


def _recover(ctrl: EdgeSessionController, root: Path, mode: str) -> EdgeSessionController:
    if mode == "recover_quarantine":
        ctrl.recover_quarantine()
        return ctrl
    ctrl.shutdown()
    return make_controller(root)  # start-up recovery path


@pytest.mark.parametrize("mode", ["recover_quarantine", "startup"])
@pytest.mark.parametrize("step", COMMIT_STEPS)
def test_crash_at_each_commit_substep(
    ds: Path, monkeypatch: pytest.MonkeyPatch, step: str, mode: str
) -> None:
    ep0_before = tree_digest(ds)
    ctrl = make_controller(ds)
    try:
        run_id, result = _crash_one_episode(ctrl, monkeypatch, {CRASH_STEP_ENV: step})
        assert result.get("ok") is not True, f"writer should have crashed before {step}: {result}"

        wal_path = ds / STAGING / run_id / "wal.json"
        if wal_path.is_file():
            status = read_json(wal_path).get("status")
            assert _wal_status_ok(step, status), (step, status)

        ctrl = _recover(ctrl, ds, mode)
        present = _present_after_recovery(step)
        assert [e["episode_index"] for e in episodes(ds)] == ([0, 1] if present else [0])
        after = tree_digest(ds)
        assert {k: after.get(k) for k in ep0_before} == ep0_before, "episode 0 bytes changed"
        if present:
            assert all(rel in after for rel in episode_rels(1))
            assert int(episodes(ds)[1]["length"]) > 0
        else:
            assert not any(rel in after for rel in episode_rels(1))
            qroot = ds / QUARANTINE
            assert qroot.is_dir() and any(p.name.startswith(run_id) for p in qroot.iterdir())
        _assert_clean(ds)

        if mode == "startup":
            nxt = record_episode(ctrl, seconds=0.25, task="w2_after_recovery")
            assert nxt.get("ok"), nxt
            assert nxt["receipt"]["episode_index"] == (2 if present else 1)
            _assert_clean(ds)
    finally:
        ctrl.shutdown()


@pytest.mark.parametrize("moves", [1, 2])
def test_crash_midway_through_moves_rolls_forward(
    ds: Path, monkeypatch: pytest.MonkeyPatch, moves: int
) -> None:
    ep0_before = tree_digest(ds)
    ctrl = make_controller(ds)
    try:
        _, result = _crash_one_episode(ctrl, monkeypatch, {CRASH_MOVES_ENV: str(moves)})
        assert result.get("ok") is not True, result
        ctrl.recover_quarantine()
        assert [e["episode_index"] for e in episodes(ds)] == [0, 1]
        after = tree_digest(ds)
        assert {k: after.get(k) for k in ep0_before} == ep0_before
        _assert_clean(ds)
    finally:
        ctrl.shutdown()


def test_startup_sweeps_unreferenced_files_into_quarantine(ds: Path) -> None:
    ep0_before = tree_digest(ds)
    orphans = {
        "data/chunk-000/episode_000005.parquet": (ds / parquet_rel(0)).read_bytes(),
        video_rel(CAMERAS[0], 5): (ds / video_rel(CAMERAS[0], 0)).read_bytes(),
        "data/chunk-000/stray.bin": b"stray-bytes",
    }
    for rel, data in orphans.items():
        (ds / rel).parent.mkdir(parents=True, exist_ok=True)
        (ds / rel).write_bytes(data)
    assert {i.code for i in verify_dataset(ds).issues} == {"orphan_file"}

    ctrl = make_controller(ds)
    ctrl.shutdown()

    assert tree_digest(ds) == ep0_before, "only the orphans may be removed"
    sweep_dirs = sorted((ds / QUARANTINE).glob("orphans_*"))
    assert sweep_dirs, "expected .robocollect_quarantine/orphans_<timestamp>/"
    swept = [p for d in sweep_dirs for p in d.rglob("*") if p.is_file()]
    swept_names = {p.name for p in swept}
    for rel in orphans:
        assert Path(rel).name in swept_names, rel
    assert any("report" in p.name and p.suffix == ".json" for p in swept), swept_names
    _assert_clean(ds)


def test_manifest_is_incremental_and_never_rehashes_old_episodes(ds: Path) -> None:
    rel = parquet_rel(0)
    old_hash = read_json(ds / "sha256sums.json")[rel]
    rewrite_parquet(ds / rel, None, compression="none")  # same rows, different bytes
    assert sha256(ds / rel) != old_hash

    ctrl = make_controller(ds)
    try:
        res = record_episode(ctrl, seconds=0.3, task="w2_incremental")
        assert res.get("ok"), res
    finally:
        ctrl.shutdown()

    manifest = read_json(ds / "sha256sums.json")
    assert manifest[rel] == old_hash, "commit must not re-hash existing episode data"
    for new_rel in episode_rels(1):
        assert manifest[new_rel] == sha256(ds / new_rel)
    report = verify_dataset(ds)
    assert {i.code for i in report.issues} == {"hash_mismatch"}
    assert all(i.episode_index == 0 and rel in i.detail for i in report.issues), report.to_dict()


def test_discard_last_keeps_dataset_verify_clean(ds: Path) -> None:
    ctrl = make_controller(ds)
    try:
        for task in ("w2_d1", "w2_d2"):
            assert record_episode(ctrl, seconds=0.25, task=task).get("ok")
        _assert_clean(ds)
        assert ctrl.discard_last()["episode_index"] == 2
        _assert_clean(ds)
        again = record_episode(ctrl, seconds=0.25, task="w2_d3")
        assert again["receipt"]["episode_index"] == 2
        _assert_clean(ds)
        for expected in (2, 1, 0):
            assert ctrl.discard_last()["episode_index"] == expected
            _assert_clean(ds)
        assert episodes(ds) == []
    finally:
        ctrl.shutdown()
