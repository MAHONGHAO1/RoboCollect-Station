"""Check 4: demonstration behavior QC (leading/trailing idle, mid-hesitation, jitter)."""

from __future__ import annotations

import numpy as np

from .types import CheckFinding, EpisodeSample, QCThresholds


def _split_arm_gripper(dim: int, joint_names: tuple[str, ...]) -> tuple[list[int], list[int]]:
    if dim <= 1:
        return list(range(dim)), []
    if joint_names and len(joint_names) == dim:
        grip = [
            i for i, name in enumerate(joint_names)
            if any(tok in name.lower() for tok in ("grip", "jaw", "finger", "claw"))
        ]
        arm = [i for i in range(dim) if i not in grip]
        if arm:
            return arm, grip
    return list(range(dim - 1)), [dim - 1]


def _compute_jitter_ratio(arm: np.ndarray) -> float:
    """Measure high-frequency direction-reversal chatter on active motion steps."""
    if arm.shape[0] < 8:
        return 0.0
    vel = np.diff(arm, axis=0)
    speed = np.linalg.norm(vel, axis=1)
    v_ref = float(np.percentile(speed, 75))
    if v_ref < 1e-4:
        return 0.0
    active = speed > (0.20 * v_ref)
    if int(np.sum(active)) < 4:
        return 0.0
    dots = np.sum(vel[:-1] * vel[1:], axis=1)
    norms = np.maximum(speed[:-1] * speed[1:], 1e-8)
    cos_sim = dots / norms
    pair_active = active[:-1] & active[1:]
    if int(np.sum(pair_active)) < 3:
        return 0.0
    reversals = np.sum((cos_sim < -0.25) & pair_active)
    return float(reversals) / float(np.sum(pair_active))


def _check_idle_and_hesitation(
    speed: np.ndarray, grip_speed: np.ndarray, th: QCThresholds
) -> list[CheckFinding]:
    findings: list[CheckFinding] = []
    n = speed.size
    v_ref = float(np.percentile(speed, 80))
    if v_ref < 1e-4:
        return findings

    active_idx = np.flatnonzero(speed > 0.12 * v_ref)
    if active_idx.size == 0:
        return findings

    first_i, last_i = int(active_idx[0]), int(active_idx[-1])
    idle_ratio = float(first_i + (n - 1 - last_i)) / float(max(1, n))
    if idle_ratio >= th.idle_fail_ratio:
        findings.append(
            CheckFinding(
                rule_id="excessive_idle",
                category="motion",
                severity="fail",
                summary_zh=f"头尾静止发呆占比过高（{idle_ratio * 100:.0f}%）",
                summary_en=f"Excessive leading/trailing idle ({idle_ratio * 100:.0f}%)",
                metrics={"idle_ratio": round(idle_ratio, 3)},
            )
        )
    elif idle_ratio >= th.idle_warn_ratio:
        findings.append(
            CheckFinding(
                rule_id="long_idle_padding",
                category="motion",
                severity="warn",
                summary_zh=f"头尾发呆略长（{idle_ratio * 100:.0f}%），建议干脆起止",
                summary_en=f"Long start/end idle padding ({idle_ratio * 100:.0f}%)",
                metrics={"idle_ratio": round(idle_ratio, 3)},
            )
        )

    span = last_i - first_i + 1
    if span >= 8:
        mid_v = speed[first_i : last_i + 1]
        mid_g = grip_speed[first_i : last_i + 1] if grip_speed.size == n else np.zeros(span)
        g_ref = float(np.percentile(grip_speed, 90)) if grip_speed.size > 0 else 0.0
        g_thresh = max(0.02, 0.15 * g_ref)
        paused = (mid_v < 0.08 * v_ref) & (mid_g < g_thresh)
        hes_ratio = float(np.mean(paused))
        if hes_ratio >= th.mid_hesitation_fail:
            findings.append(
                CheckFinding(
                    rule_id="mid_hesitation",
                    category="motion",
                    severity="fail",
                    summary_zh=f"轨迹中途长时间停顿犹豫（占有效段 {hes_ratio * 100:.0f}%）",
                    summary_en=f"Severe mid-episode hesitation ({hes_ratio * 100:.0f}%)",
                    metrics={"hesitation_ratio": round(hes_ratio, 3)},
                )
            )
        elif hes_ratio >= th.mid_hesitation_warn:
            findings.append(
                CheckFinding(
                    rule_id="mid_hesitation_warn",
                    category="motion",
                    severity="warn",
                    summary_zh=f"中途存在明显停顿试探（{hes_ratio * 100:.0f}%），下一条尽量连贯",
                    summary_en=f"Noticeable mid-episode hesitation ({hes_ratio * 100:.0f}%)",
                    metrics={"hesitation_ratio": round(hes_ratio, 3)},
                )
            )
    return findings


def check_motion_quality(sample: EpisodeSample, th: QCThresholds) -> list[CheckFinding]:
    """Check 4: idle ratio, mid-episode hesitation, and high-frequency teleop jitter."""
    state = np.asarray(sample.state, dtype=np.float64)
    if state.ndim == 1:
        state = state[:, None]
    if state.shape[0] < 6 or state.shape[1] == 0 or not np.isfinite(state).all():
        return []

    arm_dims, grip_dims = _split_arm_gripper(state.shape[1], sample.joint_names)
    arm = state[:, arm_dims]
    speed = np.linalg.norm(np.diff(arm, axis=0), axis=1)
    grip_speed = (
        np.linalg.norm(np.diff(state[:, grip_dims], axis=0), axis=1)
        if grip_dims
        else np.zeros_like(speed)
    )

    findings = _check_idle_and_hesitation(speed, grip_speed, th)
    jitter = _compute_jitter_ratio(arm)
    if jitter >= th.jitter_fail:
        findings.append(
            CheckFinding(
                rule_id="motion_jitter",
                category="motion",
                severity="fail",
                summary_zh=f"遥操动作剧烈抖动（反向振荡率 {jitter * 100:.0f}%）",
                summary_en=f"Severe teleop motion jitter ({jitter * 100:.0f}% reversals)",
                metrics={"jitter_ratio": round(jitter, 3)},
            )
        )
    elif jitter >= th.jitter_warn:
        findings.append(
            CheckFinding(
                rule_id="motion_jitter_warn",
                category="motion",
                severity="warn",
                summary_zh=f"动作略显抖动（振荡率 {jitter * 100:.0f}%），建议放稳手速",
                summary_en=f"Moderate motion jitter ({jitter * 100:.0f}% reversals)",
                metrics={"jitter_ratio": round(jitter, 3)},
            )
        )
    return findings
