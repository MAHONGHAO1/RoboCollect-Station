"""Six deterministic preflight gate checks and configuration fingerprint calculation."""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import time
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any

import av
import numpy as np

from ..adapters.protocol import HardwareAdapter


@dataclass(frozen=True)
class PreflightCheck:
    """Result of a single deterministic preflight gate."""

    check_id: str
    title: str
    passed: bool
    summary: str
    remediation: str = ""
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "check_id": self.check_id,
            "title": self.title,
            "passed": self.passed,
            "summary": self.summary,
            "remediation": self.remediation,
            "metrics": self.metrics,
        }


@dataclass(frozen=True)
class PreflightReport:
    """Aggregated preflight verdict bound to an exact hardware/IO configuration fingerprint."""

    passed: bool
    checked_at_iso: str
    config_fingerprint: str
    checks: tuple[PreflightCheck, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "checked_at_iso": self.checked_at_iso,
            "config_fingerprint": self.config_fingerprint,
            "checks": [c.to_dict() for c in self.checks],
            "failed_ids": [c.check_id for c in self.checks if not c.passed],
        }


def compute_config_fingerprint(
    *,
    adapter_id: str,
    fps: int,
    output_dir: Path,
    camera_keys: tuple[str, ...],
    sink_id: str = "lerobot_v21",
) -> str:
    """Compute SHA-256 prefix that invalidates stale preflight when hardware/IO changes."""
    payload = {
        "adapter_id": adapter_id,
        "fps": int(fps),
        "output_dir": str(Path(output_dir).resolve()),
        "camera_keys": list(camera_keys),
        "sink_id": sink_id,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def check_adapter_connected(adapter: HardwareAdapter) -> tuple[PreflightCheck, float]:
    """Verify adapter availability and live single-step probe."""
    info = adapter.info()
    if not info.available:
        return (
            PreflightCheck(
                check_id="adapter_connected",
                title="Adapter & Sensor Connectivity",
                passed=False,
                summary=info.unavailable_reason or "Adapter unavailable",
                remediation="Install required extra or switch to synthetic adapter.",
            ),
            0.0,
        )
    try:
        probe = adapter.probe()
        if not probe.get("ok"):
            return (
                PreflightCheck(
                    check_id="adapter_connected",
                    title="Adapter & Sensor Connectivity",
                    passed=False,
                    summary=str(probe.get("error") or "Probe returned ok=False"),
                    remediation="Verify camera/robot connection and retry preflight.",
                    metrics=probe,
                ),
                0.0,
            )
        sample_ms = float(probe.get("sample_ms", 0.0))
        summary = f"{info.adapter_id} ready ({len(info.cameras)} cams, {info.state_dim}-DOF)"
        return (
            PreflightCheck(
                check_id="adapter_connected",
                title="Adapter & Sensor Connectivity",
                passed=True,
                summary=summary,
                metrics=probe,
            ),
            sample_ms,
        )
    except Exception as exc:
        return (
            PreflightCheck(
                check_id="adapter_connected",
                title="Adapter & Sensor Connectivity",
                passed=False,
                summary=f"Adapter probe raised {type(exc).__name__}: {exc}",
                remediation="Check device permissions or switch adapter.",
            ),
            0.0,
        )


def check_clock_monotonic() -> PreflightCheck:
    """Verify high-resolution monotonic clock advances cleanly without coarse-tick stalls."""
    t1 = time.perf_counter_ns()
    time.sleep(0.002)
    t2 = time.perf_counter_ns()
    delta_ms = (t2 - t1) / 1e6
    ok = t2 > t1 and delta_ms < 250.0
    return PreflightCheck(
        check_id="clock_monotonic",
        title="Monotonic Clock Health",
        passed=ok,
        summary=f"Monotonic delta={delta_ms:.2f} ms" if ok else "Monotonic clock stalled",
        remediation="" if ok else "Check host system timer stability.",
        metrics={"delta_ms": round(delta_ms, 3)},
    )


def check_output_dir(output_dir: Path) -> PreflightCheck:
    """Verify output root is writable and free of symlinks (required by LeRobot/RoboData)."""
    try:
        resolved = Path(output_dir)
        resolved.mkdir(parents=True, exist_ok=True)
        for entry in resolved.rglob("*"):
            if entry.is_symlink():
                return PreflightCheck(
                    check_id="output_dir_writable",
                    title="Output Directory Writable & Symlink-Free",
                    passed=False,
                    summary=f"Symlink found in output root: {entry.name}",
                    remediation="Use a clean directory without symlinks.",
                )
        probe_file = resolved / f".preflight_probe_{time.perf_counter_ns()}.tmp"
        probe_file.write_bytes(b"ok")
        probe_file.unlink()
        return PreflightCheck(
            check_id="output_dir_writable",
            title="Output Directory Writable & Symlink-Free",
            passed=True,
            summary=f"Writable directory verified ({resolved.name})",
            metrics={"output_dir": str(resolved.resolve())},
        )
    except OSError as exc:
        return PreflightCheck(
            check_id="output_dir_writable",
            title="Output Directory Writable & Symlink-Free",
            passed=False,
            summary=f"Directory not writable: {exc}",
            remediation="Choose a writable local path with write permissions.",
        )


def check_disk_headroom(
    output_dir: Path, *, min_free_mb: float, force_fail: bool = False
) -> PreflightCheck:
    """Verify free disk headroom exceeds minimum threshold."""
    try:
        target = output_dir if output_dir.exists() else output_dir.parent
        usage = shutil.disk_usage(target)
        free_mb = 12.0 if force_fail else usage.free / (1024 * 1024)
        ok = free_mb >= min_free_mb
        msg = (
            f"{free_mb:.0f} MB free (threshold {min_free_mb:.0f} MB)"
            if ok
            else f"Insufficient free disk: {free_mb:.1f} MB < {min_free_mb:.0f} MB"
        )
        return PreflightCheck(
            check_id="disk_headroom",
            title="Disk Space Headroom",
            passed=ok,
            summary=msg,
            remediation="" if ok else "Free disk space or choose another target drive.",
            metrics={"free_mb": round(free_mb, 1), "min_free_mb": min_free_mb},
        )
    except OSError as exc:
        return PreflightCheck(
            check_id="disk_headroom",
            title="Disk Space Headroom",
            passed=False,
            summary=f"Disk usage probe failed: {exc}",
            remediation="Verify storage mount point.",
        )


def check_video_encoder(*, fps: int, force_fail: bool = False) -> PreflightCheck:
    """Run an in-memory 2-frame PyAV H.264 encode/decode round-trip check."""
    if force_fail:
        return PreflightCheck(
            check_id="video_encoder_ready",
            title="PyAV H.264 Video Encoder",
            passed=False,
            summary="Injected C4 fault: video encoder unavailable",
            remediation="Disable fault injection or verify PyAV codec support.",
        )
    buf = io.BytesIO()
    codec = "libx264"
    try:
        with av.open(buf, mode="w", format="mp4") as container:
            try:
                stream = container.add_stream("libx264", rate=fps)
            except Exception:
                codec = "mpeg4"
                stream = container.add_stream("mpeg4", rate=fps)
            stream.width = 64
            stream.height = 64
            stream.pix_fmt = "yuv420p"
            stream.time_base = Fraction(1, fps)
            img = np.zeros((64, 64, 3), dtype=np.uint8)
            for idx in range(2):
                frame = av.VideoFrame.from_ndarray(img, format="rgb24")
                frame.pts = idx
                for pkt in stream.encode(frame):
                    container.mux(pkt)
            for pkt in stream.encode():
                container.mux(pkt)
        buf.seek(0)
        with av.open(buf, mode="r") as reader:
            decoded = sum(1 for _ in reader.decode(video=0))
        return PreflightCheck(
            check_id="video_encoder_ready",
            title="PyAV H.264 Video Encoder",
            passed=decoded == 2,
            summary=f"Codec {codec} yuv420p verified (2/2 frames round-trip)",
            metrics={"codec": codec, "decoded_frames": decoded},
        )
    except Exception as exc:
        return PreflightCheck(
            check_id="video_encoder_ready",
            title="PyAV H.264 Video Encoder",
            passed=False,
            summary=f"PyAV encode probe failed: {exc}",
            remediation="Verify PyAV wheel installation.",
        )


def check_frame_rate_budget(sample_ms: float, *, fps: int, adapter_ok: bool) -> PreflightCheck:
    """Verify single-step hardware sampling fits within 85% of target frame period."""
    budget_ms = 1000.0 / float(max(1, fps))
    if not adapter_ok:
        return PreflightCheck(
            check_id="frame_rate_budget",
            title="Capture Frame-Rate Budget",
            passed=False,
            summary="Skipped because adapter connectivity check failed",
            remediation="Fix adapter connectivity first.",
            metrics={"budget_ms": round(budget_ms, 2)},
        )
    ok = sample_ms <= budget_ms * 0.85
    return PreflightCheck(
        check_id="frame_rate_budget",
        title="Capture Frame-Rate Budget",
        passed=ok,
        summary=f"Sample {sample_ms:.2f} ms <= 85% of {budget_ms:.2f} ms budget ({fps} Hz)",
        remediation="" if ok else "Lower target FPS or camera resolution.",
        metrics={"sample_ms": round(sample_ms, 3), "budget_ms": round(budget_ms, 2)},
    )
