"""Checks 1 & 3: drop/timestamp sync integrity and sensor spike / joint stall detection."""

from __future__ import annotations

import numpy as np

from .types import CheckFinding, EpisodeSample, QCThresholds


def _non_gripper_dims(dim: int, joint_names: tuple[str, ...]) -> list[int]:
    if dim <= 1:
        return list(range(dim))
    if joint_names and len(joint_names) == dim:
        arm = [
            i for i, name in enumerate(joint_names)
            if not any(tok in name.lower() for tok in ("grip", "jaw", "finger", "claw"))
        ]
        if arm:
            return arm
    return list(range(dim - 1))


def _check_timestamps(sample: EpisodeSample) -> CheckFinding | None:
    ts = np.asarray(sample.timestamps_s, dtype=np.float64).reshape(-1)
    if ts.size < 2:
        return None
    diffs = np.diff(ts)
    if not np.isfinite(ts).all() or float(np.min(diffs)) < -1e-6:
        return CheckFinding(
            rule_id="timestamp_non_monotonic",
            category="sync",
            severity="fail",
            summary_zh="时间戳出现倒退或无效值",
            summary_en="Non-monotonic or invalid timestamps detected",
            metrics={"min_dt_s": round(float(np.min(diffs)), 6)},
        )
    expected = ts[0] + np.arange(ts.size, dtype=np.float64) / float(max(1, sample.fps))
    max_err = float(np.max(np.abs(ts - expected)))
    dt = 1.0 / float(max(1, sample.fps))
    if max_err > 2.5 * dt:
        return CheckFinding(
            rule_id="timestamp_grid_drift",
            category="sync",
            severity="fail",
            summary_zh=f"时间戳漂移过大（最大偏差 {max_err * 1000:.0f} ms）",
            summary_en=f"Timestamp grid drift ({max_err * 1000:.0f} ms max error)",
            metrics={"max_err_ms": round(max_err * 1000.0, 2)},
        )
    if max_err > 1.2 * dt:
        return CheckFinding(
            rule_id="timestamp_grid_jitter",
            category="sync",
            severity="warn",
            summary_zh=f"时间戳存在轻微抖动（最大偏差 {max_err * 1000:.0f} ms）",
            summary_en=f"Mild timestamp jitter ({max_err * 1000:.0f} ms)",
            metrics={"max_err_ms": round(max_err * 1000.0, 2)},
        )
    return None


def _check_sync_audit(audit: dict[str, object], th: QCThresholds) -> list[CheckFinding]:
    findings: list[CheckFinding] = []
    captured = int(str(audit.get("captured_frames", 0) or 0))
    dropped = int(str(audit.get("dropped_frames", 0) or 0))
    max_gap = int(str(audit.get("max_gap", 0) or 0))
    if captured > 0 and dropped > 0:
        ratio = dropped / float(captured)
        if ratio > th.max_drop_ratio or max_gap > th.max_drop_gap:
            findings.append(
                CheckFinding(
                    rule_id="frame_drop_exceeded",
                    category="sync",
                    severity="fail",
                    summary_zh=f"丢帧超限（丢 {dropped}/{captured} 帧，最大连续缺口 {max_gap}）",
                    summary_en=f"Frame drops exceeded ({dropped}/{captured}, max gap {max_gap})",
                    metrics={"dropped": dropped, "captured": captured, "max_gap": max_gap},
                )
            )
        else:
            findings.append(
                CheckFinding(
                    rule_id="frame_drop_filled",
                    category="sync",
                    severity="warn",
                    summary_zh=f"存在轻微丢帧并已补齐（{dropped}/{captured} 帧）",
                    summary_en=f"Minor frame drop filled ({dropped}/{captured})",
                    metrics={"dropped": dropped, "captured": captured, "max_gap": max_gap},
                )
            )
    p95_skew = float(str(audit.get("p95_skew_ms", 0.0) or 0.0))
    if p95_skew > th.max_sync_skew_ms:
        findings.append(
            CheckFinding(
                rule_id="sync_skew_high",
                category="sync",
                severity="warn",
                summary_zh=f"多摄时间同步偏差偏高（P95 = {p95_skew:.1f} ms）",
                summary_en=f"Multi-camera sync skew high (P95 = {p95_skew:.1f} ms)",
                metrics={"p95_skew_ms": round(p95_skew, 2)},
            )
        )
    return findings


def check_sync_and_drops(sample: EpisodeSample, th: QCThresholds) -> list[CheckFinding]:
    """Check 1: episode length, timestamp grid integrity, drops, and multi-cam sync skew."""
    findings: list[CheckFinding] = []
    n_frames = int(sample.state.shape[0]) if sample.state.ndim >= 1 else 0
    if n_frames < th.min_frames:
        findings.append(
            CheckFinding(
                rule_id="episode_too_short",
                category="sync",
                severity="fail",
                summary_zh=f"轨迹过短（仅 {n_frames} 帧，低于 {th.min_frames} 帧硬门禁）",
                summary_en=f"Episode too short ({n_frames} frames < {th.min_frames})",
                metrics={"frames": n_frames, "min_frames": th.min_frames},
            )
        )
    elif n_frames < th.short_episode_warn_frames:
        findings.append(
            CheckFinding(
                rule_id="episode_short_warn",
                category="sync",
                severity="warn",
                summary_zh=f"轨迹偏短（{n_frames} 帧），确认是否过早结束",
                summary_en=f"Short episode ({n_frames} frames < {th.short_episode_warn_frames})",
                metrics={"frames": n_frames, "warn_frames": th.short_episode_warn_frames},
            )
        )
    ts_finding = _check_timestamps(sample)
    if ts_finding is not None:
        findings.append(ts_finding)
    if sample.sync_audit:
        findings.extend(_check_sync_audit(sample.sync_audit, th))
    return findings


def _detect_spike_channels(
    mat: np.ndarray, dims: list[int], th: QCThresholds
) -> tuple[int, float, bool]:
    """Detect single-step sensor spikes with automatic degree-vs-radian unit detection."""
    arm = mat[:, dims]
    in_degrees = arm.size > 0 and float(np.max(np.abs(arm))) > 6.5
    scale = float(np.pi / 180.0) if in_degrees else 1.0
    worst_dim = -1
    worst_jump_rad = 0.0
    worst_jump_raw = 0.0
    for d in dims:
        col = mat[:, d] * scale
        diffs = np.abs(np.diff(col))
        if diffs.size < 4:
            continue
        med = float(np.median(diffs))
        mad = float(np.median(np.abs(diffs - med)))
        sigma = max(1.4826 * mad, 1e-4)
        limit = max(med + th.spike_mad_k * sigma, th.spike_min_abs)
        peak = float(np.max(diffs))
        if peak > limit and peak > worst_jump_rad:
            worst_dim = d
            worst_jump_rad = peak
            worst_jump_raw = peak / scale
    return worst_dim, worst_jump_raw, in_degrees


def check_signal_health(sample: EpisodeSample, th: QCThresholds) -> list[CheckFinding]:
    """Check 3: non-finite telemetry, single-step sensor spikes, and dead/stalled arm."""
    findings: list[CheckFinding] = []
    state = np.asarray(sample.state, dtype=np.float64)
    action = np.asarray(sample.action, dtype=np.float64)
    if state.ndim == 1:
        state = state[:, None]
    if action.ndim == 1:
        action = action[:, None]
    if not np.isfinite(state).all() or (action.size > 0 and not np.isfinite(action).all()):
        return [
            CheckFinding(
                rule_id="non_finite_signal",
                category="signal",
                severity="fail",
                summary_zh="关节状态或动作存在 NaN / Inf 异常数值",
                summary_en="NaN or Inf detected in state/action telemetry",
            )
        ]
    if state.shape[0] < 4 or state.shape[1] == 0:
        return findings

    arm_dims = _non_gripper_dims(state.shape[1], sample.joint_names)
    worst_dim, worst_jump, in_degrees = _detect_spike_channels(state, arm_dims, th)
    if worst_dim >= 0:
        name = (
            sample.joint_names[worst_dim]
            if worst_dim < len(sample.joint_names)
            else f"j{worst_dim}"
        )
        unit = "°" if in_degrees else " rad"
        findings.append(
            CheckFinding(
                rule_id="sensor_spike",
                category="signal",
                severity="fail",
                summary_zh=f"关节 {name} 出现传感器飞点跳变（单步 {worst_jump:.2f}{unit}）",
                summary_en=f"Sensor spike on {name} (jump {worst_jump:.2f}{unit})",
                metrics={
                    "channel": name,
                    "max_jump": round(worst_jump, 4),
                    "unit": "deg" if in_degrees else "rad",
                },
            )
        )

    arm_scale = float(np.pi / 180.0) if in_degrees else 1.0
    arm_span = np.ptp(state[:, arm_dims] * arm_scale, axis=0)
    if float(np.max(arm_span)) < th.stall_range_eps:
        findings.append(
            CheckFinding(
                rule_id="joint_stall",
                category="signal",
                severity="fail",
                summary_zh="机械臂关节全程几乎未移动，疑似卡死或未连上真机",
                summary_en="Arm joints remained frozen across the entire episode",
                metrics={"max_arm_span": round(float(np.max(arm_span)), 6)},
            )
        )
    return findings
