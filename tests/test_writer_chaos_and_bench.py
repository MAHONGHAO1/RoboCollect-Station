"""Integration tests for isolated writer subprocess, crash recovery, chaos suite, bench, and CLI."""

from __future__ import annotations

import json
import time
from pathlib import Path

import av
import pyarrow.parquet as pq

from robocollect.bench import run_steady_state_benchmark
from robocollect.cli import main as cli_main
from robocollect.engine.paths import STAGING_DIR_NAME
from robocollect.engine.session import EdgeSessionController
from robocollect.faults.verify import verify_chaos_suite


def test_isolated_writer_commits_valid_lerobot_v21_episode(tmp_path: Path) -> None:
    ds_dir = tmp_path / "session"
    ctrl = EdgeSessionController(output_dir=ds_dir, fps=30, width=160, height=120)
    try:
        rep = ctrl.run_preflight()
        assert rep.passed is True
        started = ctrl.start_recording(task_prompt="pick_cube")
        assert started["writer_pid"] > 0
        time.sleep(0.75)
        result = ctrl.stop_recording()
        assert result["ok"] is True
        frames = int(result["frames_written"])
        assert frames >= 10

        info = json.loads((ds_dir / "meta" / "info.json").read_text(encoding="utf-8"))
        assert info["codebase_version"] == "v2.1"
        assert info["total_episodes"] == 1
        assert info["total_frames"] == frames
        assert (ds_dir / "meta" / "episodes_stats.jsonl").is_file()
        assert (ds_dir / "sha256sums.json").is_file()

        table = pq.read_table(ds_dir / "data" / "chunk-000" / "episode_000000.parquet")
        assert len(table) == frames

        for cam in ("observation.images.cam_top", "observation.images.cam_wrist"):
            mp4 = ds_dir / "videos" / "chunk-000" / cam / "episode_000000.mp4"
            assert mp4.is_file()
            with av.open(str(mp4), mode="r") as container:
                decoded = sum(1 for _ in container.decode(video=0))
            assert decoded == frames
    finally:
        ctrl.shutdown()


def test_startup_recovers_orphan_staging_automatically(tmp_path: Path) -> None:
    ds_dir = tmp_path / "crashed_session"
    orphan = ds_dir / STAGING_DIR_NAME / "run_orphan_001"
    orphan.mkdir(parents=True)
    (orphan / "wal.json").write_text(
        json.dumps({"status": "writing", "frames_written": 4}), encoding="utf-8"
    )
    (orphan / "partial.mp4").write_bytes(b"incomplete")

    ctrl = EdgeSessionController(output_dir=ds_dir, fps=30, width=160, height=120)
    try:
        snap = ctrl.snapshot()
        assert snap["state"] == "IDLE"
        assert len(snap["quarantined_runs"]) == 1
        assert snap["quarantined_runs"][0]["run_id"] == "run_orphan_001"
        assert not orphan.exists()
    finally:
        ctrl.shutdown()


def test_verify_chaos_suite_passes_all_six_scenarios(tmp_path: Path) -> None:
    report = verify_chaos_suite(work_root=tmp_path / "chaos")
    assert report["total_count"] == 6
    assert report["passed"] is True, json.dumps(report, indent=2)


def test_steady_state_benchmark_passes_all_gates(tmp_path: Path) -> None:
    report = run_steady_state_benchmark(
        duration_s=2.0,
        fps=30,
        width=320,
        height=240,
        output_dir=tmp_path / "bench",
    )
    assert report["passed"] is True, json.dumps(report, indent=2)
    assert report["metrics"]["frames_dropped"] == 0


def test_cli_doctor_record_and_quick_bench(tmp_path: Path, capsys) -> None:
    assert cli_main(["doctor", "--json"]) == 0
    doc_payload = json.loads(capsys.readouterr().out)
    assert doc_payload["app_version"]
    assert "sinks" in doc_payload

    rec_dir = tmp_path / "cli_rec"
    assert (
        cli_main(
            [
                "record",
                "--output-dir",
                str(rec_dir),
                "--duration",
                "0.7",
                "--width",
                "160",
                "--height",
                "120",
            ]
        )
        == 0
    )
    rec_out = json.loads(capsys.readouterr().out)
    assert rec_out["ok"] is True

    assert cli_main(["bench", "--quick", "--output-dir", str(tmp_path / "cli_bench")]) == 0
    bench_out = json.loads(capsys.readouterr().out)
    assert bench_out["passed"] is True
