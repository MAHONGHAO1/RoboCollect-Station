"""Bounded ApproximateTimeSynchronizer and per-episode sync audit accumulator."""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .clock import StreamSample, SyncPolicy


@dataclass(frozen=True)
class AlignedBundle:
    """Time-aligned multi-stream snapshot with exact skew and per-stream offsets."""

    ref_ts_ns: int
    samples: dict[str, StreamSample]
    stream_timestamps_ns: dict[str, int]
    per_stream_offset_ms: dict[str, float]
    skew_ms: float
    exceeds_max_skew: bool
    severely_skewed: bool
    stale_streams: tuple[str, ...]


class ApproximateTimeSynchronizer:
    """Thread-safe nearest-timestamp aligner over bounded per-stream ring buffers."""

    def __init__(
        self,
        stream_ids: tuple[str, ...],
        *,
        policy: SyncPolicy | None = None,
        buffer_size: int = 16,
    ) -> None:
        self._stream_ids = tuple(stream_ids)
        self._policy = policy or SyncPolicy()
        self._buf_size = max(4, int(buffer_size))
        self._lock = threading.Lock()
        self._buffers: dict[str, deque[StreamSample]] = {
            sid: deque(maxlen=self._buf_size) for sid in self._stream_ids
        }

    @property
    def policy(self) -> SyncPolicy:
        return self._policy

    def push(self, sample: StreamSample) -> None:
        """Append a newly captured sensor sample into its bounded ring buffer."""
        with self._lock:
            buf = self._buffers.get(sample.stream_id)
            if buf is None:
                buf = deque(maxlen=self._buf_size)
                self._buffers[sample.stream_id] = buf
                self._stream_ids = (*self._stream_ids, sample.stream_id)
            buf.append(sample)

    def clear(self) -> None:
        with self._lock:
            for buf in self._buffers.values():
                buf.clear()

    def _pick_nearest(self, buf: deque[StreamSample], ref_ts_ns: int) -> StreamSample | None:
        if not buf:
            return None
        best = buf[-1]
        best_err = abs(best.sensor_ts_ns - ref_ts_ns)
        for item in buf:
            err = abs(item.sensor_ts_ns - ref_ts_ns)
            if err < best_err:
                best = item
                best_err = err
        return best

    def align(self, ref_ts_ns: int | None = None) -> AlignedBundle:
        """Align all streams to ref_ts_ns (defaults to latest sample across streams)."""
        now_ns = time.perf_counter_ns()
        with self._lock:
            if ref_ts_ns is None:
                latest_ts = [b[-1].sensor_ts_ns for b in self._buffers.values() if b]
                ref_ts_ns = max(latest_ts) if latest_ts else now_ns
            picked: dict[str, StreamSample] = {}
            for sid in self._stream_ids:
                item = self._pick_nearest(self._buffers[sid], ref_ts_ns)
                if item is not None:
                    picked[sid] = item

        ts_map = {sid: item.sensor_ts_ns for sid, item in picked.items()}
        offsets_ms = {
            sid: round((ts - ref_ts_ns) / 1e6, 3) for sid, ts in ts_map.items()
        }
        if len(ts_map) >= 2:
            skew_ms = (max(ts_map.values()) - min(ts_map.values())) / 1e6
        elif len(ts_map) == 1:
            only_ts = next(iter(ts_map.values()))
            skew_ms = abs(only_ts - ref_ts_ns) / 1e6
        else:
            skew_ms = 0.0

        stale: list[str] = []
        for sid in self._stream_ids:
            item = picked.get(sid)
            if item is None or abs(now_ns - item.host_rx_ns) / 1e6 > self._policy.stale_timeout_ms:
                stale.append(sid)

        return AlignedBundle(
            ref_ts_ns=ref_ts_ns,
            samples=picked,
            stream_timestamps_ns=ts_map,
            per_stream_offset_ms=offsets_ms,
            skew_ms=round(float(skew_ms), 3),
            exceeds_max_skew=skew_ms > self._policy.max_skew_ms,
            severely_skewed=skew_ms > self._policy.degraded_skew_ms,
            stale_streams=tuple(stale),
        )


@dataclass
class EpisodeSyncAudit:
    """Streaming per-episode time-synchronization audit written to meta/sync_audit.jsonl."""

    sync_mode: str = "physics_lockstep"
    reference_clock: str = "perf_counter_ns"
    policy: SyncPolicy = field(default_factory=SyncPolicy)
    _skews_ms: list[float] = field(default_factory=list)
    _violation_frames: list[int] = field(default_factory=list)
    _offset_sums: dict[str, float] = field(default_factory=dict)
    _offset_counts: dict[str, int] = field(default_factory=dict)

    def reset(self, *, sync_mode: str = "physics_lockstep") -> None:
        self.sync_mode = sync_mode
        self._skews_ms.clear()
        self._violation_frames.clear()
        self._offset_sums.clear()
        self._offset_counts.clear()

    def record(
        self,
        frame_index: int,
        *,
        skew_ms: float,
        sync_mode: str | None = None,
        per_stream_offset_ms: dict[str, float] | None = None,
    ) -> bool:
        """Record one frame's skew; return True if it violates max_skew_ms."""
        if sync_mode:
            self.sync_mode = sync_mode
        val = max(0.0, float(skew_ms))
        self._skews_ms.append(val)
        for key, off in (per_stream_offset_ms or {}).items():
            self._offset_sums[key] = self._offset_sums.get(key, 0.0) + float(off)
            self._offset_counts[key] = self._offset_counts.get(key, 0) + 1
        violated = val > self.policy.max_skew_ms
        if violated and len(self._violation_frames) < 64:
            self._violation_frames.append(int(frame_index))
        return violated

    def summary(self, *, episode_index: int) -> dict[str, Any]:
        arr = np.asarray(self._skews_ms, dtype=np.float64)
        n = int(arr.size)
        p50 = float(np.percentile(arr, 50)) if n > 0 else 0.0
        p95 = float(np.percentile(arr, 95)) if n > 0 else 0.0
        p99 = float(np.percentile(arr, 99)) if n > 0 else 0.0
        mx = float(np.max(arr)) if n > 0 else 0.0
        violations = int(np.sum(arr > self.policy.max_skew_ms)) if n > 0 else 0
        mean_offsets = {
            k: round(self._offset_sums[k] / max(1, self._offset_counts[k]), 3)
            for k in sorted(self._offset_sums)
        }
        return {
            "episode_index": int(episode_index),
            "sync_mode": self.sync_mode,
            "reference_clock": self.reference_clock,
            "max_skew_threshold_ms": round(float(self.policy.max_skew_ms), 3),
            "frame_count": n,
            "p50_skew_ms": round(p50, 3),
            "p95_skew_ms": round(p95, 3),
            "p99_skew_ms": round(p99, 3),
            "max_skew_ms": round(mx, 3),
            "violation_count": violations,
            "violation_frames": list(self._violation_frames),
            "per_stream_offset_ms": mean_offsets,
        }
