"""Regression tests for v0.5 self-review P1 fixes, CLI shift wiring, and RoboData parity."""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path
from typing import Any

import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from robocollect.adapters.protocol import AdapterInfo, CameraSpec, CapturedStep, HardwareAdapter
from robocollect.adapters.registry import ADAPTER_REGISTRY
from robocollect.cli import main as cli_main
from robocollect.cli import resolve_robodata_cli
from robocollect.cli_shift import parse_adapter_options
from robocollect.engine.session import EdgeSessionController
from robocollect.export import export_dataset_v3
from robocollect.qc.coverage import CoverageTracker
from robocollect.qc.runner import EpisodeQCEngine
from robocollect.qc.types import EpisodeSample, QCThresholds
from robocollect.verify import verify_dataset
from robocollect.watch import CompanionWatchController


def _textured_rgb(h: int = 120, w: int = 160, tick: int = 0) -> np.ndarray:
    yy, xx = np.mgrid[0:h, 0:w]
    return np.stack(
        [
            ((xx * 3 + tick * 7) % 200 + 35).astype(np.uint8),
            ((yy * 5 + tick * 5) % 190 + 40).astype(np.uint8),
            (((xx ^ yy) * 2 + tick * 9) % 180 + 45).astype(np.uint8),
        ],
        axis=-1,
    )


def _write_mp4(path: Path, frames: list[np.ndarray], fps: int = 30) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    h, w = frames[0].shape[:2]
    with av.open(str(path), mode="w") as container:
        stream = container.add_stream("h264", rate=fps)
        stream.width = w
        stream.height = h
        stream.pix_fmt = "yuv420p"
        for f in frames:
            vf = av.VideoFrame.from_ndarray(f, format="rgb24")
            for pkt in stream.encode(vf):
                container.mux(pkt)
        for pkt in stream.encode():
            container.mux(pkt)


def test_export_v3_exclude_filled_handles_list_payload(tmp_path: Path) -> None:
    """P1 #1: `filled_frames` in sync_audit.jsonl is a list[int]; `--exclude-filled` must not crash."""
    ds_dir = tmp_path / "ds_filled"
    ctrl = EdgeSessionController(
        output_dir=ds_dir,
        adapter_id="synthetic",
        fps=30,
        width=160,
        height=120,
        queue_capacity=4,
        drop_fill_max_ratio=1.0,
        drop_fill_max_gap=10**6,
    )
    try:
        assert ctrl.run_preflight().passed
        # Episode 0: real C2 slow-disk backpressure -> genuine list[int] filled_frames in sync_audit
        ctrl.update_chaos({"c2_slow_disk_ms": 200.0})
        ctrl.start_recording(task_prompt="filled_filter_task")
        time.sleep(0.85)
        r0 = ctrl.stop_recording()
        assert r0.get("ok") is True and len(r0["receipt"]["filled_frames"]) > 0

        # Episode 1: clean zero-drop recording
        ctrl.update_chaos({"c2_slow_disk_ms": 0.0})
        ctrl.start_recording(task_prompt="filled_filter_task")
        time.sleep(0.55)
        r1 = ctrl.stop_recording()
        assert r1.get("ok") is True and r1["receipt"]["filled_frames"] == []
    finally:
        ctrl.shutdown()

    out_dir = tmp_path / "out_v3_no_filled"
    rep = export_dataset_v3(ds_dir, out_dir, exclude_filled=True)
    assert rep.ok is True, rep.to_dict()
    assert rep.episodes_exported == 1
    assert rep.skipped_indices == [0]


def test_watch_v30_slices_video_timestamps_and_reads_real_tasks(tmp_path: Path) -> None:
    """P1 #2: v3.0 chunk MP4 must be sliced per episode timestamp, and real task names preserved."""
    root = tmp_path / "v30_multi"
    (root / "meta" / "episodes" / "chunk-000").mkdir(parents=True)
    (root / "data" / "chunk-000").mkdir(parents=True)
    cam = "observation.images.cam_top"

    n = 15
    fps = 30
    t_ep = np.arange(n, dtype=np.float64) / float(fps)
    s0 = np.column_stack([np.linspace(0.0, 0.5, n), np.linspace(0.1, 0.4, n), np.zeros((n, 4))])
    s1 = np.column_stack([np.linspace(-0.5, 0.0, n), np.linspace(0.1, 0.4, n), np.zeros((n, 4))])

    # Concatenated 1.0s video: first 0.5s clean textured (ep 0), second 0.5s pitch-black (ep 1)
    good_frames = [_textured_rgb(120, 160, tick=i) for i in range(n)]
    black_frames = [np.zeros((120, 160, 3), dtype=np.uint8) for _ in range(n)]
    _write_mp4(root / "videos" / cam / "chunk-000" / "file-000.mp4", good_frames + black_frames, fps)

    pq.write_table(
        pa.table(
            {
                "episode_index": [0] * n + [1] * n,
                "timestamp": [*t_ep.tolist(), *t_ep.tolist()],
                "observation.state": [*s0.tolist(), *s1.tolist()],
                "action": [*s0.tolist(), *s1.tolist()],
            }
        ),
        root / "data" / "chunk-000" / "file-000.parquet",
    )
    pq.write_table(
        pa.Table.from_pylist(
            [
                {
                    "episode_index": 0,
                    "tasks": ["pick_cup"],
                    f"videos/{cam}/chunk_index": 0,
                    f"videos/{cam}/file_index": 0,
                    f"videos/{cam}/from_timestamp": 0.0,
                    f"videos/{cam}/to_timestamp": 0.5,
                },
                {
                    "episode_index": 1,
                    "tasks": ["stack_block"],
                    f"videos/{cam}/chunk_index": 0,
                    f"videos/{cam}/file_index": 0,
                    f"videos/{cam}/from_timestamp": 0.5,
                    f"videos/{cam}/to_timestamp": 1.0,
                },
            ]
        ),
        root / "meta" / "episodes" / "chunk-000" / "file-000.parquet",
    )
    (root / "meta" / "info.json").write_text(
        json.dumps(
            {
                "codebase_version": "v3.0",
                "fps": fps,
                "robot_type": "so101_follower",
                "features": {
                    "observation.state": {"dtype": "float32", "names": ["j0", "j1", "j2", "j3", "j4", "gripper"]},
                    cam: {"dtype": "video", "shape": [120, 160, 3]},
                },
            }
        ),
        encoding="utf-8",
    )

    watcher = CompanionWatchController(root, state_dir=tmp_path / "st_v30", stable_ms=0.0)
    reps = watcher.poll_once()
    by_ep = {r.episode_index: r for r in reps}
    assert set(by_ep.keys()) == {0, 1}
    assert by_ep[0].task == "pick_cup"
    assert by_ep[0].light == "green", by_ep[0].to_dict()
    assert by_ep[1].task == "stack_block"
    assert by_ep[1].light == "red"
    assert any(f.rule_id == "black_frame" for f in by_ep[1].findings)


class _OpposingMotionAdapter(HardwareAdapter):
    """Deterministic adapter whose direction reverses on each new open/episode."""

    def __init__(self) -> None:
        self.direction = 1.0

    def info(self) -> AdapterInfo:
        return AdapterInfo(
            adapter_id="_test_opposing",
            label="Opposing Motion Test",
            robot_type="so101_follower",
            fps=30,
            state_dim=6,
            action_dim=6,
            joint_names=("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"),
            cameras=(CameraSpec("observation.images.cam_top", 160, 120, 30),),
            mode="synthetic",
        )

    def open(self) -> None:
        return None

    def close(self) -> None:
        return None

    def probe(self) -> dict[str, Any]:
        return {"ok": True, "adapter_id": "_test_opposing"}

    def read_step(self, step_index: int, elapsed_s: float) -> CapturedStep:
        prog = min(1.0, step_index / 18.0)
        p = prog if self.direction > 0 else (1.0 - prog)
        s = np.array([0.45 * p, 0.3 + 0.35 * np.sin(np.pi * p), -0.5 + 0.25 * p, 0.1, 0.0, float(p > 0.5)], dtype=np.float32)
        return CapturedStep(
            seq=step_index,
            timestamp_s=round(elapsed_s, 6),
            monotonic_ns=time.perf_counter_ns(),
            state=s,
            action=s.copy(),
            images={"observation.images.cam_top": _textured_rgb(120, 160, tick=step_index)},
            camera_status={"observation.images.cam_top": "ok"},
        )


def test_managed_mode_emits_action_conflict_and_persists_across_restart(tmp_path: Path) -> None:
    """P1 #3: Managed mode reports action conflicts and CoverageTracker persists anchors."""
    adapter = _OpposingMotionAdapter()
    ADAPTER_REGISTRY.register(
        "_test_opposing",
        factory=lambda *_a, **_kw: adapter,
        descriptor=lambda *_a, **_kw: adapter.info(),
    )
    ds_dir = tmp_path / "ds_conflict"
    ctrl = EdgeSessionController(
        output_dir=ds_dir, adapter_id="_test_opposing", fps=30, width=160, height=120
    )
    try:
        assert ctrl.run_preflight().passed
        adapter.direction = 1.0
        ctrl.start_recording(task_prompt="same_task")
        time.sleep(0.65)
        r0 = ctrl.stop_recording()
        assert r0["ok"] is True
        assert r0["qc_report"]["conflict_with"] == []

        adapter.direction = -1.0
        ctrl.start_recording(task_prompt="same_task")
        time.sleep(0.65)
        r1 = ctrl.stop_recording()
        assert r1["ok"] is True
        assert 0 in r1["qc_report"]["conflict_with"], r1["qc_report"]
        assert any(f["rule_id"] == "action_conflict" for f in r1["qc_report"]["findings"])
    finally:
        ctrl.shutdown()
        ADAPTER_REGISTRY.unregister("_test_opposing")

    # Simulate process restart: fresh CoverageTracker restores anchors from coverage_state.json
    reloaded = CoverageTracker(state_dir=ds_dir / ".robocollect_qc")
    rev_prog = np.linspace(1.0, 0.0, 20)
    rev_state = np.column_stack(
        [0.45 * rev_prog, 0.3 + 0.35 * np.sin(np.pi * rev_prog), -0.5 + 0.25 * rev_prog, np.full(20, 0.1), np.zeros(20), (rev_prog > 0.5).astype(float)]
    ).astype(np.float32)
    sample = EpisodeSample(
        episode_index=99,
        task="same_task",
        fps=30,
        timestamps_s=np.arange(20, dtype=np.float64) / 30.0,
        state=rev_state,
        action=rev_state.copy(),
    )
    conflicts, _ = reloaded.check_conflicts(sample, QCThresholds())
    assert 0 in conflicts


def test_cli_shift_and_robodata_rule_parity(tmp_path: Path) -> None:
    """Wave 2 CLI shift smoke + cross-repo RoboData green-parity check when CLI is present."""
    ns = argparse.Namespace(
        env_id=None,
        robot_type="so101_follower",
        robot_cameras="{wrist: {type: opencv, index_or_path: 0, width: 640, height: 480, fps: 30}}",
    )
    opts = parse_adapter_options(ns)
    assert opts is not None
    assert opts["robot_type"] == "so101_follower"
    assert "wrist" in opts["cameras"]

    shift_ds = tmp_path / "cli_shift_ds"
    rc = cli_main(
        [
            "shift",
            "--output-dir",
            str(shift_ds),
            "--adapter",
            "synthetic",
            "--width",
            "160",
            "--height",
            "120",
            "--episodes",
            "2",
            "--episode-time",
            "0.55",
            "--reset-time",
            "0.15",
            "--task",
            "parity_task",
            "--json",
        ]
    )
    assert rc == 0
    assert verify_dataset(shift_ds).ok is True

    robodata_exe = resolve_robodata_cli()
    if robodata_exe:
        proc = subprocess.run(
            [robodata_exe, "check", "--data-root", str(shift_ds), "--fail-on-incomplete"],
            cwd=str(tmp_path),
            capture_output=True,
            text=True,
            check=False,
        )
        assert proc.returncode == 0, f"RoboData rejected clean green dataset: {proc.stdout}\n{proc.stderr}"


def test_real_so100_degree_units_and_pick_place_return_have_zero_false_positives(
    tmp_path: Path,
) -> None:
    """Real-world calibration: degree-unit SO-100 motion & pick-and-place return trips stay GREEN."""
    engine = EpisodeQCEngine(state_dir=tmp_path / "so100_deg_state")
    names = (
        "main_shoulder_pan",
        "main_shoulder_lift",
        "main_elbow_flex",
        "main_wrist_flex",
        "main_wrist_roll",
        "main_gripper",
    )
    n = 90
    t = np.arange(n, dtype=np.float64) / 30.0
    # Smooth degree-unit pick-and-place (outbound 0->0.5, return 0.5->1.0) with ~6 deg/step velocity
    arc = np.sin(np.pi * np.linspace(0.0, 1.0, n))
    for ep in range(6):
        offset = (ep - 2.5) * 4.0
        st = np.column_stack(
            [
                10.0 + offset + 55.0 * arc,
                130.0 + 40.0 * arc,
                120.0 + 35.0 * arc,
                10.0 + 50.0 * arc,
                -5.0 + 70.0 * arc,
                np.where(np.linspace(0.0, 1.0, n) > 0.45, 22.0, 2.0),
            ]
        ).astype(np.float32)
        sample = EpisodeSample(
            episode_index=ep,
            task="pick_candy",
            fps=30,
            timestamps_s=t,
            state=st,
            action=st.copy(),
            joint_names=names,
            robot_type="so100",
        )
        rep, cov = engine.evaluate(sample)
        assert rep.light == "green", f"ep#{ep} false alert: {rep.to_dict()}"
        assert cov.mode == "builtin_fk"

    # Real degree-unit encoder glitch (+55 deg in 1 step) MUST still trigger RED sensor_spike
    glitch_st = st.copy()
    glitch_st[30, 4] += 55.0
    bad_rep, _ = engine.evaluate(
        EpisodeSample(
            episode_index=99,
            task="pick_candy",
            fps=30,
            timestamps_s=t,
            state=glitch_st,
            action=glitch_st.copy(),
            joint_names=names,
            robot_type="so100",
        ),
        update_coverage=False,
    )
    assert bad_rep.light == "red"
    assert any(f.rule_id == "sensor_spike" for f in bad_rep.findings)
