"""Composable preflight runner executing core checks plus adapter-contributed checks."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from ..adapters.protocol import HardwareAdapter
from .checks import (
    PreflightCheck,
    PreflightReport,
    check_adapter_connected,
    check_clock_monotonic,
    check_disk_headroom,
    check_frame_rate_budget,
    check_output_dir,
    check_video_encoder,
    compute_config_fingerprint,
)
from .sync_calib_checks import check_spatial_calibration_ready, check_time_sync_health


def run_preflight(
    adapter: HardwareAdapter,
    *,
    output_dir: Path,
    sink_id: str = "lerobot_v21",
    min_free_mb: float = 256.0,
    inject_disk_low: bool = False,
    inject_encoder_fail: bool = False,
    strict_calib_sync: bool = False,
) -> PreflightReport:
    """Execute 8 core gates + optional adapter-specific checks and bind config fingerprint."""
    info = adapter.info()
    adapter_check, sample_ms = check_adapter_connected(adapter)
    checks: list[PreflightCheck] = [
        adapter_check,
        check_clock_monotonic(),
        check_output_dir(output_dir),
        check_disk_headroom(output_dir, min_free_mb=min_free_mb, force_fail=inject_disk_low),
        check_video_encoder(fps=info.fps, force_fail=inject_encoder_fail),
        check_frame_rate_budget(sample_ms, fps=info.fps, adapter_ok=adapter_check.passed),
        check_time_sync_health(adapter, strict=strict_calib_sync),
        check_spatial_calibration_ready(adapter, strict=strict_calib_sync),
    ]
    for extra_fn in adapter.extra_preflight_checks():
        extra_result = extra_fn()
        if isinstance(extra_result, PreflightCheck):
            checks.append(extra_result)

    fingerprint = compute_config_fingerprint(
        adapter_id=info.adapter_id,
        fps=info.fps,
        output_dir=output_dir,
        camera_keys=tuple(c.key for c in info.cameras),
        sink_id=sink_id,
    )
    return PreflightReport(
        passed=all(c.passed for c in checks),
        checked_at_iso=datetime.now(timezone.utc).isoformat(),
        config_fingerprint=fingerprint,
        checks=tuple(checks),
    )
