"""Unit tests covering Wave 1/Wave 2 USB bridge, export filters, HDF5 watch, and CLI error paths."""

from __future__ import annotations

import json
import sys
import time
import types
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from robocollect.adapters.lerobot_robot.adapter import LeRobotHardwareAdapter
from robocollect.adapters.lerobot_robot.camera_bridge import (
    MultiUsbCameraBridge,
    import_lerobot_camera_config,
)
from robocollect.cli import main as cli_main
from robocollect.engine.loop_runner import ShiftCommand, ShiftLoopConfig, ShiftLoopRunner
from robocollect.engine.session import EdgeSessionController
from robocollect.export import export_dataset_v3
from robocollect.export.v3_writer import _aggregate_camera_stats, _feature_stats
from robocollect.watch.loaders import EpisodeRef, detect_watch_format, load_episode_sample
from robocollect.watch.v3_meta import _load_v3_tasks


class _FakeCv2Capture:
    def __init__(self, idx: Any, *, ok: bool = True) -> None:
        self._idx = idx
        self._ok = ok
        self.released = False
        self._n = 0

    def isOpened(self) -> bool:
        return self._ok

    def set(self, _prop: int, _val: float) -> bool:
        return True

    def read(self) -> tuple[bool, np.ndarray]:
        self._n += 1
        time.sleep(0.005)
        frame = np.full((60, 80, 3), (self._n * 17) % 200 + 30, dtype=np.uint8)
        return True, frame

    def release(self) -> None:
        self.released = True


class _FakeRobot:
    def connect(self) -> None:
        return None

    def disconnect(self) -> None:
        return None

    def get_observation(self) -> dict[str, Any]:
        return {"j0": 0.1, "j1": -0.2, "j2": 0.3, "j3": 0.0, "j4": 0.1, "gripper": 0.5}

    def send_action(self, _action: dict[str, Any]) -> None:
        return None


def test_usb_camera_bridge_and_lerobot_usb_preflight(monkeypatch: pytest.MonkeyPatch) -> None:
    import cv2

    assert import_lerobot_camera_config("") == {}
    assert import_lerobot_camera_config({"top": {"type": "opencv"}}) == {"top": {"type": "opencv"}}
    with pytest.raises(ValueError):
        import_lerobot_camera_config("[1, 2, 3]")

    created: list[_FakeCv2Capture] = []

    def _make_cap(idx: Any) -> _FakeCv2Capture:
        cap = _FakeCv2Capture(idx, ok=(idx != 99))
        created.append(cap)
        return cap

    monkeypatch.setattr(cv2, "VideoCapture", _make_cap)

    # Open failure rolls back already-opened handles cleanly
    bad_bridge = MultiUsbCameraBridge(
        {"a": {"type": "opencv", "index_or_path": 0}, "b": {"type": "opencv", "index_or_path": 99}}
    )
    with pytest.raises(RuntimeError, match="Unable to open USB camera"):
        bad_bridge.open()
    assert created[0].released is True

    # Healthy USB camera route via LeRobotHardwareAdapter + sustained FPS preflight check
    adapter = LeRobotHardwareAdapter(
        robot_type="so101_follower",
        fps=10,
        width=80,
        height=60,
        cameras={"wrist": {"type": "opencv", "index_or_path": 0, "width": 80, "height": 60, "fps": 10}},
        robot=_FakeRobot(),
    )
    try:
        probe = adapter.probe()
        assert probe["ok"] is True
        time.sleep(0.08)
        step = adapter.read_step(1, 0.1)
        assert "observation.images.wrist" in step.images
        assert adapter.get_sync_status()["sync_mode"] == "approx_time_sync"
        checks = adapter.extra_preflight_checks()
        assert len(checks) == 1
        fps_res = checks[0]()
        assert fps_res.check_id == "usb_camera_sustained_fps"
        assert fps_res.passed is True
    finally:
        adapter.close()

    # Unavailable adapter probe returns clean ok=False error without crashing
    missing = LeRobotHardwareAdapter(robot_type="so101_follower")
    if not missing.info().available:
        assert missing.probe()["ok"] is False


def test_export_v3_filters_and_error_branches(tmp_path: Path) -> None:
    ds_dir = tmp_path / "src_ds"
    ctrl = EdgeSessionController(output_dir=ds_dir, adapter_id="synthetic", fps=30, width=160, height=120)
    try:
        assert ctrl.run_preflight().passed
        for _ in range(2):
            ctrl.start_recording(task_prompt="filter_task")
            time.sleep(0.55)
            assert ctrl.stop_recording().get("ok") is True
    finally:
        ctrl.shutdown()

    # Inject a synthetic red entry for ep 1 in qc_ledger and filled frame for ep 0 in sync_audit
    qc_dir = ds_dir / ".robocollect_qc"
    qc_dir.mkdir(parents=True, exist_ok=True)
    (qc_dir / "qc_ledger.jsonl").write_text(
        json.dumps({"episode_index": 1, "light": "red"}) + "\n", encoding="utf-8"
    )
    out_filtered = tmp_path / "out_v3"
    rep = export_dataset_v3(ds_dir, out_filtered, exclude_red=True)
    assert rep.ok is True
    assert rep.episodes_exported == 1
    assert rep.skipped_indices == [1]

    # Verify v3.0 schema parity with official lerobot>=0.7 (clean info, quantiles, pandas task index)
    v3_info = json.loads((out_filtered / "meta" / "info.json").read_text(encoding="utf-8"))
    assert v3_info["codebase_version"] == "v3.0"
    assert v3_info["splits"] == {"train": "0:1"}
    for legacy_key in ("generator", "total_chunks", "total_videos"):
        assert legacy_key not in v3_info

    v3_stats = json.loads((out_filtered / "meta" / "stats.json").read_text(encoding="utf-8"))
    for feat_key in v3_info["features"]:
        assert feat_key in v3_stats, f"Missing feature {feat_key} in v3 meta/stats.json"
    for feat in ("observation.state", "action"):
        for q_key in ("q01", "q10", "q50", "q90", "q99"):
            assert q_key in v3_stats[feat]
    # 1D and 0-row edge cases in _feature_stats never crash and always return list-valued stats
    s1d = _feature_stats(np.arange(5, dtype=np.float64))
    assert isinstance(s1d["min"], list) and len(s1d["min"]) == 1
    s0 = _feature_stats(np.empty((0, 3), dtype=np.float64))
    assert s0["count"] == [0] and s0["min"] == [0.0, 0.0, 0.0]

    tasks_tbl = pq.read_table(out_filtered / "meta" / "tasks.parquet")
    pandas_meta = json.loads((tasks_tbl.schema.metadata or {})[b"pandas"].decode("utf-8"))
    assert pandas_meta["index_columns"] == ["task"]
    assert _load_v3_tasks(out_filtered) == {0: "filter_task"}

    # Verify v3_meta reader also handles legacy __index_level_0__ tasks.parquet
    legacy_root = tmp_path / "legacy_v3_tasks"
    (legacy_root / "meta").mkdir(parents=True)
    pq.write_table(
        pa.table({"task_index": [0], "__index_level_0__": ["legacy_pick"]}),
        legacy_root / "meta" / "tasks.parquet",
    )
    assert _load_v3_tasks(legacy_root) == {0: "legacy_pick"}

    # Refuses to overwrite existing directory unless overwrite=True
    rep_exists = export_dataset_v3(ds_dir, out_filtered, overwrite=False)
    assert rep_exists.ok is False and "already exists" in rep_exists.error

    # Official loader failure AND uncaught exception both propagate cleanly into ExportV3Report
    rep_fail_loader = export_dataset_v3(
        ds_dir, out_filtered, overwrite=True, official_loader_check=lambda _p: False
    )
    assert rep_fail_loader.ok is False and rep_fail_loader.official_loader_checked is True
    assert rep_fail_loader.error

    def _boom(_p: Path) -> bool:
        raise RuntimeError("codec missing")

    rep_exc_loader = export_dataset_v3(
        ds_dir, out_filtered, overwrite=True, official_loader_check=_boom
    )
    assert rep_exc_loader.ok is False and rep_exc_loader.official_loader_checked is True
    assert "codec missing" in rep_exc_loader.error

    # CLI export without --v3 returns non-zero cleanly
    assert cli_main(["export", str(ds_dir), "-o", str(tmp_path / "no_flag")]) == 2

    # Corrupted source fails verify gate before export
    (ds_dir / "meta" / "info.json").unlink()
    rep_bad = export_dataset_v3(ds_dir, tmp_path / "out_bad")
    assert rep_bad.ok is False and "verify" in rep_bad.error


def test_watch_hdf5_loader_with_mocked_h5py(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    h5_dir = tmp_path / "aloha_h5"
    h5_dir.mkdir()
    h5_file = h5_dir / "episode_0.hdf5"
    h5_file.write_bytes(b"FAKE_H5_HEADER")
    assert detect_watch_format(h5_dir) == "hdf5_per_episode"

    class _FakeDataset:
        def __init__(self, arr: np.ndarray) -> None:
            self._arr = arr

        def __getitem__(self, item: Any) -> np.ndarray:
            return self._arr[item]

        @property
        def shape(self) -> tuple[int, ...]:
            return self._arr.shape

    class _FakeFile(dict[str, Any]):
        def __init__(self, _path: str, _mode: str) -> None:
            super().__init__()
            n = 20
            qpos = np.linspace(0.0, 0.5, n * 6, dtype=np.float32).reshape(n, 6)
            imgs = np.full((n, 60, 80, 3), 120, dtype=np.uint8)
            self["action"] = _FakeDataset(qpos)
            self["observations/qpos"] = _FakeDataset(qpos)
            self["observations/images"] = {"cam_high": _FakeDataset(imgs)}

        def __enter__(self) -> _FakeFile:
            return self

        def __exit__(self, *_a: Any) -> None:
            return None

    fake_h5py = types.ModuleType("h5py")
    fake_h5py.File = _FakeFile  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "h5py", fake_h5py)

    ref = EpisodeRef(
        episode_index=0, fmt="hdf5_per_episode", data_path=h5_file, task="h5_task", fps=30
    )
    sample = load_episode_sample(ref)
    assert sample.state.shape == (20, 6)
    assert "observation.images.cam_high" in sample.sampled_frames


def test_v3_camera_stats_edge_cases_and_boundary_discard(tmp_path: Path) -> None:
    """Guard _aggregate_camera_stats against count=0, mixed shapes, bad JSON/MP4, and late hotkeys."""
    src = tmp_path / "src_cam"
    out = tmp_path / "out_cam"
    (src / "meta").mkdir(parents=True)
    bad_mp4 = out / "videos" / "observation.images.bad" / "chunk-000" / "file-000.mp4"
    bad_mp4.parent.mkdir(parents=True)
    bad_mp4.write_bytes(b"")  # 0-byte corrupt MP4 fallback

    z = [[[0.0]], [[0.0]], [[0.0]]]
    lines = [
        "{not valid json",
        json.dumps(
            {
                "episode_index": 0,
                "stats": {
                    "observation.images.ok": {"min": z, "max": z, "mean": z, "std": z, "count": [0]},
                    "observation.images.bad": {"mean": [0.5, 0.5, 0.5], "count": [4]},
                },
            }
        ),
        json.dumps(
            {
                "episode_index": 1,
                "stats": {
                    "observation.images.ok": {
                        "min": [0.2, 0.3, 0.4],
                        "max": [0.8, 0.9, 1.0],
                        "mean": [0.5, 0.6, 0.7],
                        "std": [0.1, 0.1, 0.1],
                        "count": [11],
                    }
                },
            }
        ),
        json.dumps(
            {
                "episode_index": 2,
                "stats": {
                    "observation.images.ok": {
                        "min": [[[0.1]], [[0.2]], [[0.3]]],
                        "max": [[[0.9]], [[0.95]], [[1.0]]],
                        "mean": [[[0.5]], [[0.6]], [[0.7]]],
                        "std": [[[0.1]], [[0.1]], [[0.1]]],
                        "count": 10,
                    }
                },
            }
        ),
    ]
    (src / "meta" / "episodes_stats.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    cam_stats = _aggregate_camera_stats(
        src, out, ["observation.images.ok", "observation.images.bad"], kept_old_indices={0, 1, 2}
    )
    ok_st = cam_stats["observation.images.ok"]
    assert ok_st["count"] == [21]
    assert np.asarray(ok_st["min"]).shape == (3, 1, 1)
    assert np.allclose(np.asarray(ok_st["min"]).reshape(3), [0.1, 0.2, 0.3])
    bad_st = cam_stats["observation.images.bad"]
    assert bad_st["count"] == [0]
    assert np.asarray(bad_st["mean"]).shape == (3, 1, 1)

    # Late DISCARD_RETRY pushed during stop_recording() is honored rather than dropped
    from robocollect.engine.state_machine import SessionState as _SS

    class _LateDiscardCtrl:
        def __init__(self) -> None:
            self.state = _SS.ARMED
            self.calls = 0
            self.runner: ShiftLoopRunner | None = None

        def start_recording(self, *, task_prompt: str = "", prewarmed_writer: Any = None) -> dict[str, Any]:
            _ = task_prompt, prewarmed_writer
            self.calls += 1
            self.state = _SS.RECORDING
            return {"ok": True}

        def stop_recording(self) -> dict[str, Any]:
            if self.calls == 1 and self.runner is not None:
                self.runner.push_command(ShiftCommand.DISCARD_RETRY)
            self.state = _SS.ARMED
            return {"ok": True}

        def discard_last(self) -> dict[str, Any]:
            return {"discarded": True}

    fake = _LateDiscardCtrl()
    runner = ShiftLoopRunner(
        fake,  # type: ignore[arg-type]
        ShiftLoopConfig(num_episodes=1, episode_time_s=0.005, reset_time_s=0.0, prewarm_writer=False, poll_interval_s=0.001),
    )
    fake.runner = runner
    rep = runner.run()
    assert rep.committed_episodes == 1
    assert rep.discarded_episodes == 1
