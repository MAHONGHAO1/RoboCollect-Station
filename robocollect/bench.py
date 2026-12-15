"""Reproducible edge steady-state benchmark measuring Hz, P95/P99 latency, RSS plateau, and drops."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import time
from typing import Any

import numpy as np

from .engine.capture_loop import EdgeSessionController


def run_steady_state_benchmark(
    *,
    duration_s: float = 10.0,
    fps: int = 30,
    width: int = 640,
    height: int = 480,
    output_dir: Path | None = None,
) -> dict[str, Any]:
    """Run sustained multi-camera edge capture and quantify memory/latency/frame-drop bounds."""
    if output_dir is not None:
        return _execute_benchmark(
            Path(output_dir), duration_s=duration_s, fps=fps, width=width, height=height
        )
    with tempfile.TemporaryDirectory(prefix="robocollect_bench_") as tmp_dir:
        return _execute_benchmark(
            Path(tmp_dir), duration_s=duration_s, fps=fps, width=width, height=height
        )


def _execute_benchmark(
    dataset_root: Path,
    *,
    duration_s: float,
    fps: int,
    width: int,
    height: int,
) -> dict[str, Any]:
    ctrl = EdgeSessionController(
        output_dir=dataset_root,
        adapter_id="synthetic",
        fps=fps,
        width=width,
        height=height,
    )
    try:
        preflight = ctrl.run_preflight()
        if not preflight.passed:
            raise RuntimeError(f"Benchmark preflight failed: {preflight.to_dict()['failed_ids']}")
        ctrl.start_recording(task_prompt="steady_state_benchmark")
        t0 = time.perf_counter()
        time.sleep(max(1.0, float(duration_s)))
        snap = ctrl.snapshot()
        elapsed_s = time.perf_counter() - t0
        result = ctrl.stop_recording()

        history = snap["telemetry_history"]
        latencies = [float(p["step_latency_ms"]) for p in history] or [0.0]
        writer_rss = [float(p["writer_rss_mb"]) for p in history if float(p["writer_rss_mb"]) > 0]
        parent_rss = [float(p["parent_rss_mb"]) for p in history] or [0.0]

        frames_written = int(result.get("frames_written", 0))
        frames_dropped = int(snap["telemetry"]["frames_dropped"])
        achieved_fps = frames_written / max(0.1, elapsed_s)
        rss_growth_mb = (
            round(writer_rss[-1] - writer_rss[0], 2) if len(writer_rss) >= 2 else 0.0
        )
        writer_rss_peak = round(max(writer_rss), 2) if writer_rss else round(float(result.get("rss_mb", 0.0)), 2)

        gates = {
            "commit_ok": bool(result.get("ok")),
            "zero_dropped_frames": frames_dropped == 0,
            "bounded_writer_rss": writer_rss_peak < 350.0,
            "p99_step_under_budget": float(np.percentile(latencies, 99)) < (1000.0 / float(fps)),
        }
        return {
            "passed": all(gates.values()),
            "gates": gates,
            "config": {
                "duration_s": round(elapsed_s, 2),
                "target_fps": fps,
                "resolution": f"{width}x{height}",
                "cameras": 2,
            },
            "metrics": {
                "frames_written": frames_written,
                "frames_dropped": frames_dropped,
                "achieved_fps": round(achieved_fps, 2),
                "step_latency_p50_ms": round(float(np.percentile(latencies, 50)), 2),
                "step_latency_p95_ms": round(float(np.percentile(latencies, 95)), 2),
                "step_latency_p99_ms": round(float(np.percentile(latencies, 99)), 2),
                "parent_rss_peak_mb": round(max(parent_rss), 2),
                "writer_rss_peak_mb": writer_rss_peak,
                "writer_rss_growth_mb": rss_growth_mb,
                "max_queue_depth": int(snap["telemetry"]["max_queue_depth"]),
            },
            "dataset_root": str(dataset_root),
        }
    finally:
        ctrl.shutdown()


def format_benchmark_summary(report: dict[str, Any]) -> str:
    """Format concise JSON/human summary for CLI output."""
    return json.dumps(report, indent=2, ensure_ascii=False)
