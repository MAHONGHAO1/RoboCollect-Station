"""Clock descriptors, sync policies, and monotonic clock health probes."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SyncPolicy:
    """Dual-threshold soft-alignment policy for multi-stream capture.

    - skew <= max_skew_ms: ideal lockstep / soft-aligned capture
    - max_skew_ms < skew <= degraded_skew_ms: keep frame, flag DEGRADED, record outlier
    - age > stale_timeout_ms: mark stream stale / dropped
    """

    max_skew_ms: float = 15.0
    degraded_skew_ms: float = 80.0
    stale_timeout_ms: float = 500.0

    def to_dict(self) -> dict[str, float]:
        return {
            "max_skew_ms": round(float(self.max_skew_ms), 3),
            "degraded_skew_ms": round(float(self.degraded_skew_ms), 3),
            "stale_timeout_ms": round(float(self.stale_timeout_ms), 3),
        }


@dataclass(frozen=True)
class StreamSample:
    """Single timestamped sample produced by a camera or sensor stream."""

    stream_id: str
    sensor_ts_ns: int
    host_rx_ns: int
    payload: Any


@dataclass(frozen=True)
class ClockHealth:
    """Monotonic clock resolution and stability probe result."""

    ok: bool
    clock_source: str
    probe_delta_ms: float
    jitter_ms: float
    wall_offset_ms: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "clock_source": self.clock_source,
            "probe_delta_ms": round(self.probe_delta_ms, 4),
            "jitter_ms": round(self.jitter_ms, 4),
            "wall_offset_ms": round(self.wall_offset_ms, 3),
        }


def measure_clock_health() -> ClockHealth:
    """Measure monotonic QPC clock monotonicity and short-interval jitter."""
    samples_ms: list[float] = []
    wall_deltas_ms: list[float] = []
    for _ in range(3):
        t0 = time.perf_counter_ns()
        w0 = time.time_ns()
        time.sleep(0.001)
        t1 = time.perf_counter_ns()
        w1 = time.time_ns()
        mono_ms = (t1 - t0) / 1e6
        wall_ms = (w1 - w0) / 1e6
        samples_ms.append(mono_ms)
        wall_deltas_ms.append(abs(wall_ms - mono_ms))

    positive = all(d > 0.0 for d in samples_ms)
    mean_ms = sum(samples_ms) / len(samples_ms)
    jitter_ms = max(samples_ms) - min(samples_ms)
    max_wall_diff = max(wall_deltas_ms)
    return ClockHealth(
        ok=positive and mean_ms < 50.0,
        clock_source="perf_counter_ns",
        probe_delta_ms=mean_ms,
        jitter_ms=jitter_ms,
        wall_offset_ms=max_wall_diff,
    )
