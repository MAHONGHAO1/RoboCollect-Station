"""Real-time edge telemetry ring buffer and process resource sampler."""

from __future__ import annotations

import os
from collections import deque
from typing import Any

import psutil


class TelemetryHub:
    """Maintains bounded real-time FPS, latency, queue depth, and RSS/CPU history."""

    def __init__(self, *, target_fps: int, queue_capacity: int, max_points: int = 240) -> None:
        self._proc = psutil.Process(os.getpid())
        self._proc.cpu_percent(interval=None)
        self._target_fps = int(target_fps)
        self._queue_capacity = int(queue_capacity)
        self._ring: deque[dict[str, Any]] = deque(maxlen=max_points)
        self._latest: dict[str, Any] = self._empty_point()

    def _empty_point(self) -> dict[str, Any]:
        return {
            "ts_s": 0.0,
            "actual_fps": 0.0,
            "target_fps": self._target_fps,
            "step_latency_ms": 0.0,
            "parent_rss_mb": round(self._proc.memory_info().rss / (1024 * 1024), 2),
            "parent_cpu_pct": 0.0,
            "writer_rss_mb": 0.0,
            "writer_cpu_pct": 0.0,
            "writer_pid": 0,
            "queue_depth": 0,
            "max_queue_depth": 0,
            "queue_capacity": self._queue_capacity,
            "frames_captured": 0,
            "frames_written": 0,
            "frames_dropped": 0,
            "sync_skew_ms": 0.0,
        }

    def reset(self, *, target_fps: int, writer_pid: int = 0) -> None:
        self._target_fps = int(target_fps)
        self._ring.clear()
        self._latest = self._empty_point()
        self._latest["writer_pid"] = int(writer_pid)

    def record(
        self,
        *,
        elapsed_s: float,
        actual_fps: float,
        step_latency_ms: float,
        writer_pid: int,
        writer_rss_mb: float,
        writer_cpu_pct: float,
        queue_depth: int,
        max_queue_depth: int,
        frames_captured: int,
        frames_written: int,
        frames_dropped: int,
        sync_skew_ms: float = 0.0,
    ) -> dict[str, Any]:
        point: dict[str, Any] = {
            "ts_s": round(elapsed_s, 3),
            "actual_fps": round(actual_fps, 2),
            "target_fps": self._target_fps,
            "step_latency_ms": round(step_latency_ms, 2),
            "parent_rss_mb": round(self._proc.memory_info().rss / (1024 * 1024), 2),
            "parent_cpu_pct": round(self._proc.cpu_percent(interval=None), 1),
            "writer_rss_mb": round(writer_rss_mb, 2),
            "writer_cpu_pct": round(writer_cpu_pct, 1),
            "writer_pid": writer_pid,
            "queue_depth": queue_depth,
            "max_queue_depth": max_queue_depth,
            "queue_capacity": self._queue_capacity,
            "frames_captured": frames_captured,
            "frames_written": frames_written,
            "frames_dropped": frames_dropped,
            "sync_skew_ms": round(float(sync_skew_ms), 3),
        }
        self._latest = point
        self._ring.append(point)
        return point

    @property
    def latest(self) -> dict[str, Any]:
        return dict(self._latest)

    def history(self) -> list[dict[str, Any]]:
        return list(self._ring)
