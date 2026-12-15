"""Six-point deterministic preflight gate that blocks recording until hardware & IO are healthy."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from fractions import Fraction
import hashlib
import io
import json
from pathlib import Path
import shutil
import time
from typing import Any

import av
import numpy as np

from .adapters.protocol import HardwareAdapter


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
    """Aggregated preflight verdict bound to an exact configuration fingerprint."""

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
) -> str:
    """Compute stable SHA-256 prefix that invalidates stale preflight when hardware/IO settings change."""
    payload = {
        "adapter_id": adapter_id,
        "fps": int(fps),
        "output_dir": str(Path(output_dir).resolve()),
        "camera_keys": list(camera_keys),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _check_adapter(adapter: HardwareAdapter) -> tuple[PreflightCheck, float]:
    info = adapter.info()
    if not info.available:
        return (
            PreflightCheck(
                check_id="adapter_connected",
                title="Adapter & Sensor Connectivity",
                passed=False,
                summary=info.unavailable_reason or "Adapter unavailable",
                remediation="Install required optional dependency or switch to synthetic adapter.",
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
        return (
            PreflightCheck(
                check_id="adapter_connected",
                title="Adapter & Sensor Connectivity",
                passed=True,
                summary=f"{info.adapter_id} ready ({len(info.cameras)} cameras, {info.state_dim}-DOF)",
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


def _check_clock_monotonic() -> PreflightCheck:
    t1 = time.perf_counter_ns()
    time.sleep(0.002)
    t2 = time.perf_counter_ns()
    delta_ms = (t2 - t1) / 1e6
    ok = t2 > t1 and delta_ms < 250.0
    return PreflightCheck(
        check_id="clock_monotonic",
        title="Monotonic Clock Health",
        passed=ok,
        summary=f"Monotonic delta={delta_ms:.2f} ms" if ok else "Monotonic clock stalled or jumped",
        remediation="" if ok else "Check host system timer stability.",
        metrics={"delta_ms": round(delta_ms, 3)},
    )


def _check_output_dir(output_dir: Path) -> PreflightCheck:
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
                    remediation="Use a clean directory without symlinks (required by LeRobot/RoboData).",
                )
        probe_file = resolved / f".preflight_probe_{time.monotonic_ns()}.tmp"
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


def _check_disk_headroom(
    output_dir: Path,
    *,
    min_free_mb: float,
    force_fail: bool = False,
) -> PreflightCheck:
    try:
        usage = shutil.disk_usage(output_dir if output_dir.exists() else output_dir.parent)
        free_mb = 12.0 if force_fail else usage.free / (1024 * 1024)
        ok = free_mb >= min_free_mb
        return PreflightCheck(
            check_id="disk_headroom",
            title="Disk Space Headroom",
            passed=ok,
            summary=(
                f"{free_mb:.0f} MB free (threshold {min_free_mb:.0f} MB)"
                if ok
                else f"Insufficient free disk: {free_mb:.1f} MB < {min_free_mb:.0f} MB"
            ),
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


def _check_video_encoder(*, fps: int, force_fail: bool = False) -> PreflightCheck:
    if force_fail:
        return PreflightCheck(
            check_id="video_encoder_ready",
            title="PyAV H.264 Video Encoder",
            passed=False,
            summary="Injected C4 fault: video encoder unavailable",
            remediation="Disable fault injection or verify PyAV/FFmpeg codec support.",
        )
    buf = io.BytesIO()
    codec_used = "libx264"
    try:
        with av.open(buf, mode="w", format="mp4") as container:
            try:
                stream = container.add_stream("libx264", rate=fps)
            except Exception:
                codec_used = "mpeg4"
                stream = container.add_stream("mpeg4", rate=fps)
            stream.width = 64
            stream.height = 64
            stream.pix_fmt = "yuv420p"
            stream.time_base = Fraction(1, fps)
            img = np.zeros((64, 64, 3), dtype=np.uint8)
            for idx in range(2):
                frame = av.VideoFrame.from_ndarray(img, format="rgb24")
                frame.pts = idx
                for packet in stream.encode(frame):
                    container.mux(packet)
            for packet in stream.encode():
                container.mux(packet)
        buf.seek(0)
        with av.open(buf, mode="r") as reader:
            decoded = sum(1 for _ in reader.decode(video=0))
        ok = decoded == 2
        return PreflightCheck(
            check_id="video_encoder_ready",
            title="PyAV H.264 Video Encoder",
            passed=ok,
            summary=f"Codec {codec_used} yuv420p verified (2/2 frames round-trip)",
            metrics={"codec": codec_used, "decoded_frames": decoded},
        )
    except Exception as exc:
        return PreflightCheck(
            check_id="video_encoder_ready",
            title="PyAV H.264 Video Encoder",
            passed=False,
            summary=f"PyAV encode probe failed: {exc}",
            remediation="Verify PyAV wheel installation and codec availability.",
        )


def _check_frame_rate_budget(sample_ms: float, *, fps: int, adapter_ok: bool) -> PreflightCheck:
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


def run_preflight(
    adapter: HardwareAdapter,
    *,
    output_dir: Path,
    min_free_mb: float = 256.0,
    inject_disk_low: bool = False,
    inject_encoder_fail: bool = False,
) -> PreflightReport:
    """Execute all 6 deterministic preflight checks and return a bound PreflightReport."""
    info = adapter.info()
    adapter_check, sample_ms = _check_adapter(adapter)
    checks = (
        adapter_check,
        _check_clock_monotonic(),
        _check_output_dir(output_dir),
        _check_disk_headroom(output_dir, min_free_mb=min_free_mb, force_fail=inject_disk_low),
        _check_video_encoder(fps=info.fps, force_fail=inject_encoder_fail),
        _check_frame_rate_budget(sample_ms, fps=info.fps, adapter_ok=adapter_check.passed),
    )
    fingerprint = compute_config_fingerprint(
        adapter_id=info.adapter_id,
        fps=info.fps,
        output_dir=output_dir,
        camera_keys=tuple(c.key for c in info.cameras),
    )
    return PreflightReport(
        passed=all(c.passed for c in checks),
        checked_at_iso=datetime.now(timezone.utc).isoformat(),
        config_fingerprint=fingerprint,
        checks=checks,
    )
