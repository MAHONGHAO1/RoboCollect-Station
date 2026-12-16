"""Tests for multi-stream ApproximateTimeSynchronizer, async multi-cam USB, and sync sidecars."""

from __future__ import annotations

import json
import sys
import time
import types
from pathlib import Path
from typing import Any

import numpy as np

from robocollect.adapters.webcam import WebcamAdapter
from robocollect.engine.session import EdgeSessionController
from robocollect.sync import (
    ApproximateTimeSynchronizer,
    EpisodeSyncAudit,
    StreamSample,
    SyncPolicy,
    measure_clock_health,
)


def test_clock_health_and_approximate_time_sync_dual_threshold() -> None:
    health = measure_clock_health()
    assert health.ok is True
    assert health.clock_source == "perf_counter_ns"

    sync = ApproximateTimeSynchronizer(
        ("cam_a", "cam_b"),
        policy=SyncPolicy(max_skew_ms=15.0, degraded_skew_ms=80.0, stale_timeout_ms=500.0),
    )
    now_ns = time.perf_counter_ns()
    # Aligned within 4 ms
    sync.push(StreamSample("cam_a", now_ns, now_ns, "fa0"))
    sync.push(StreamSample("cam_b", now_ns + 4_000_000, now_ns, "fb0"))
    b_ok = sync.align(now_ns + 2_000_000)
    assert b_ok.skew_ms == 4.0
    assert b_ok.exceeds_max_skew is False
    assert b_ok.stale_streams == ()

    # Mild skew (30 ms > 15 ms, <= 80 ms) -> keep frame, flag exceeds_max_skew
    sync.clear()
    sync.push(StreamSample("cam_a", now_ns, now_ns, "fa1"))
    sync.push(StreamSample("cam_b", now_ns + 30_000_000, now_ns, "fb1"))
    b_mild = sync.align(now_ns)
    assert b_mild.skew_ms == 30.0
    assert b_mild.exceeds_max_skew is True
    assert b_mild.severely_skewed is False

    # Stale stream (> 500 ms old)
    sync.clear()
    old_ns = now_ns - 700_000_000
    sync.push(StreamSample("cam_a", now_ns, now_ns, "fa2"))
    sync.push(StreamSample("cam_b", old_ns, old_ns, "fb2"))
    b_stale = sync.align(now_ns)
    assert "cam_b" in b_stale.stale_streams

    audit = EpisodeSyncAudit(sync_mode="approx_time_sync")
    assert audit.record(0, skew_ms=4.0, per_stream_offset_ms={"cam_a": 0.0, "cam_b": 4.0}) is False
    assert audit.record(1, skew_ms=28.0, per_stream_offset_ms={"cam_a": 0.0, "cam_b": 28.0}) is True
    summary = audit.summary(episode_index=0)
    assert summary["violation_count"] == 1
    assert summary["violation_frames"] == [1]
    assert summary["max_skew_ms"] == 28.0


def test_multi_camera_async_webcam_adapter(monkeypatch: Any) -> None:
    class _FakeCap:
        def __init__(self, idx: int) -> None:
            self.idx = idx
            self.opened = True

        def isOpened(self) -> bool:
            return self.opened

        def set(self, prop: int, val: float) -> bool:
            _ = (prop, val)
            return True

        def read(self) -> tuple[bool, np.ndarray]:
            time.sleep(0.005)
            frame = np.full((60, 80, 3), 40 + self.idx * 50, dtype=np.uint8)
            return True, frame

        def release(self) -> None:
            self.opened = False

    fake_cv2 = types.SimpleNamespace(
        CAP_PROP_FRAME_WIDTH=3,
        CAP_PROP_FRAME_HEIGHT=4,
        CAP_PROP_FPS=5,
        INTER_AREA=3,
        COLOR_BGR2RGB=4,
        VideoCapture=lambda idx: _FakeCap(idx),
        resize=lambda img, dsize, interpolation=3: np.zeros((dsize[1], dsize[0], 3), dtype=np.uint8),
        cvtColor=lambda img, code: img,
    )
    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)
    monkeypatch.setattr("robocollect.adapters.webcam.webcam_extra_installed", lambda: True)

    adapter = WebcamAdapter(camera_indices=(0, 1), fps=30, width=160, height=120)
    try:
        probe = adapter.probe()
        assert probe["ok"] is True
        assert probe["sync_mode"] == "approx_time_sync"
        step = adapter.read_step(0, 0.0)
        assert set(step.images.keys()) == {
            "observation.images.cam_usb_0",
            "observation.images.cam_usb_1",
        }
        assert step.sync_mode == "approx_time_sync"
        assert step.sync_skew_ms < 250.0
    finally:
        adapter.close()


def test_session_persists_sync_audit_and_calibration_and_discards_cleanly(tmp_path: Path) -> None:
    out_dir = tmp_path / "sync_sidecar_session"
    ctrl = EdgeSessionController(output_dir=out_dir, adapter_id="synthetic", fps=30, width=160, height=120)
    try:
        assert ctrl.run_preflight().passed is True
        ctrl.start_recording()
        time.sleep(0.45)
        assert ctrl.stop_recording()["ok"] is True

        cal_path = out_dir / "meta" / "calibration.json"
        audit_path = out_dir / "meta" / "sync_audit.jsonl"
        assert cal_path.is_file()
        assert audit_path.is_file()
        rows = [json.loads(ln) for ln in audit_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert len(rows) == 1
        assert rows[0]["episode_index"] == 0
        assert rows[0]["max_skew_ms"] == 0.0
        manifest = json.loads((out_dir / "sha256sums.json").read_text(encoding="utf-8"))
        assert "meta/calibration.json" in manifest
        assert "meta/sync_audit.jsonl" in manifest

        # Discard episode 0 -> sync_audit row 0 must also be removed atomically
        disc = ctrl.discard_last()
        assert disc["discarded"] is True
        rows_after = [
            json.loads(ln) for ln in audit_path.read_text(encoding="utf-8").splitlines() if ln.strip()
        ]
        assert rows_after == []
    finally:
        ctrl.shutdown()
