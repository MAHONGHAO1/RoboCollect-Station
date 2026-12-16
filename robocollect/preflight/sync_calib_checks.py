"""Preflight checks #7 & #8: multi-stream time synchronization and spatial calibration."""

from __future__ import annotations

from ..adapters.protocol import HardwareAdapter
from ..calibration import validate_calibration
from ..sync import measure_clock_health
from .checks import PreflightCheck


def check_time_sync_health(adapter: HardwareAdapter, *, strict: bool = False) -> PreflightCheck:
    """Verify monotonic clock stability and cross-stream sync skew."""
    clock = measure_clock_health()
    status = adapter.get_sync_status()
    mode = str(status.get("sync_mode", "polling"))
    last_skew = float(status.get("last_skew_ms", 0.0))
    max_skew = float(status.get("max_skew_ms", 15.0))
    stale = list(status.get("stale_streams") or [])

    if not clock.ok:
        return PreflightCheck(
            check_id="time_sync_health",
            title="Multi-Stream Time Sync",
            passed=False,
            summary="Monotonic reference clock probe failed",
            remediation="Verify OS high-resolution clock stability.",
            metrics={"clock": clock.to_dict(), "sync": status},
        )
    skew_ok = last_skew <= max_skew and not stale
    if mode == "physics_lockstep" or skew_ok:
        return PreflightCheck(
            check_id="time_sync_health",
            title="Multi-Stream Time Sync",
            passed=True,
            summary=f"{mode} ready (skew {last_skew:.1f}ms <= {max_skew:.0f}ms)",
            metrics={"clock": clock.to_dict(), "sync": status, "strict": strict},
        )
    passed = not strict
    label = "BLOCKED" if strict else "WARN"
    return PreflightCheck(
        check_id="time_sync_health",
        title="Multi-Stream Time Sync",
        passed=passed,
        summary=f"[{label}] {mode} skew {last_skew:.1f}ms > {max_skew:.0f}ms (stale={len(stale)})",
        remediation="Check USB bandwidth/hub or disable strict sync gate for dry runs.",
        metrics={"clock": clock.to_dict(), "sync": status, "strict": strict, "warn": not strict},
    )


def check_spatial_calibration_ready(
    adapter: HardwareAdapter, *, strict: bool = False, max_reproj_px: float = 1.5
) -> PreflightCheck:
    """Verify camera intrinsics and hand-eye extrinsics validity (soft-warn unless strict)."""
    info = adapter.info()
    expected = tuple(c.key for c in info.cameras)
    cal = adapter.get_calibration()
    result = validate_calibration(cal, expected_cameras=expected, max_reproj_px=max_reproj_px)
    source = str(result.get("source", "uncalibrated"))

    if result["valid"]:
        reproj = float(result.get("max_reprojection_error_px", 0.0))
        return PreflightCheck(
            check_id="spatial_calibration_ready",
            title="Spatial Calibration (Intrinsics & Hand-Eye)",
            passed=True,
            summary=f"{source} ({result['camera_count']} cams, reproj {reproj:.2f}px)",
            metrics={**result, "strict": strict},
        )
    if not strict and not result["calibrated"]:
        return PreflightCheck(
            check_id="spatial_calibration_ready",
            title="Spatial Calibration (Intrinsics & Hand-Eye)",
            passed=True,
            summary="Uncalibrated (warn; run ChArUco wizard or enable strict gate to block)",
            remediation="Open Calibration modal to scan ChArUco board once and save.",
            metrics={**result, "strict": strict, "warn": True},
        )
    issues = "; ".join(result.get("issues") or ["uncalibrated"])
    return PreflightCheck(
        check_id="spatial_calibration_ready",
        title="Spatial Calibration (Intrinsics & Hand-Eye)",
        passed=False,
        summary=f"Calibration gate blocked: {issues}",
        remediation="Run ChArUco calibration wizard until reprojection <= 1.5px.",
        metrics={**result, "strict": strict},
    )
