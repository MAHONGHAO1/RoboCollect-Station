"""Motion-anchor sampling, opposing action-conflict detection, and JSON persistence."""

from __future__ import annotations

from typing import Any

import numpy as np

from .types import CheckFinding, QCThresholds

ANCHORS_PER_EP = 12
MAX_HISTORY_EPS = 120


def sample_motion_anchors(state: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Extract up to 12 evenly spaced (state, velocity) anchors from an episode trajectory."""
    s = np.asarray(state, dtype=np.float64)
    if s.ndim == 1:
        s = s[:, None]
    if s.shape[0] < 6 or s.shape[1] == 0:
        return np.zeros((0, 1), dtype=np.float64), np.zeros((0, 1), dtype=np.float64)
    h = min(3, max(1, s.shape[0] // 8))
    base = s[:-h]
    vel = s[h:] - s[:-h]
    n_pick = min(ANCHORS_PER_EP, base.shape[0])
    pick = np.unique(np.linspace(0, base.shape[0] - 1, n_pick).round().astype(int))
    return base[pick], vel[pick]


def detect_conflicts(
    new_s: np.ndarray,
    new_v: np.ndarray,
    history: list[tuple[int, np.ndarray, np.ndarray]],
    th: QCThresholds,
    *,
    exclude_episode: int | None = None,
) -> list[int]:
    """Detect prior same-task episodes taking opposing action directions at similar states."""
    if new_s.shape[0] < 3 or not history:
        return []
    dim = new_s.shape[1]
    comparable = [
        h for h in history if h[1].shape[1] == dim and h[0] != exclude_episode
    ]
    if not comparable:
        return []
    all_s = np.vstack([new_s] + [h[1] for h in comparable])
    s_std = np.maximum(np.std(all_s, axis=0), 1e-3)
    new_sn = new_s / s_std
    new_mag = np.linalg.norm(new_v, axis=1)
    new_vref = max(float(np.percentile(new_mag, 75)), 1e-4)
    new_vn = new_v / np.maximum(new_mag[:, None], 1e-5)
    new_prog = np.linspace(0.0, 1.0, new_s.shape[0])

    conflicts: list[int] = []
    for prev_idx, prev_s, prev_v in comparable:
        if prev_s.shape[0] < 3:
            continue
        prev_sn = prev_s / s_std
        prev_mag = np.linalg.norm(prev_v, axis=1)
        prev_vref = max(float(np.percentile(prev_mag, 75)), 1e-4)
        prev_vn = prev_v / np.maximum(prev_mag[:, None], 1e-5)
        prev_prog = np.linspace(0.0, 1.0, prev_s.shape[0])
        diff_sn = new_sn[:, None, :] - prev_sn[None, :, :]
        dists = np.linalg.norm(diff_sn, axis=2) / np.sqrt(float(dim))
        cos_mat = new_vn @ prev_vn.T
        phase_diff = np.abs(new_prog[:, None] - prev_prog[None, :])
        moving = (new_mag[:, None] > 0.25 * new_vref) & (prev_mag[None, :] > 0.25 * prev_vref)
        opposing = (
            (dists < th.conflict_state_dist)
            & (cos_mat < th.conflict_cos_thresh)
            & (phase_diff <= th.conflict_phase_window)
            & moving
        )
        distinct_hits = int(np.sum(np.any(opposing, axis=1)))
        if distinct_hits >= th.conflict_min_hits:
            conflicts.append(prev_idx)
    return conflicts


def build_conflict_findings(conflicts: list[int]) -> list[CheckFinding]:
    """Convert conflicting episode indices into actionable bilingual CheckFinding items."""
    if not conflicts:
        return []
    first_c = conflicts[0]
    return [
        CheckFinding(
            rule_id="action_conflict",
            category="coverage",
            severity="warn",
            summary_zh=f"与第 #{first_c} 条同位姿动作方向相反，容易把策略训懵",
            summary_en=f"Opposing action direction vs episode #{first_c} at similar state",
            metrics={"conflict_episodes": conflicts[:5]},
        )
    ]


def serialize_anchors(
    anchors: list[tuple[int, np.ndarray, np.ndarray]],
) -> list[dict[str, Any]]:
    """Compact JSON representation of motion anchors for cross-restart conflict memory."""
    out: list[dict[str, Any]] = []
    for ep_idx, s_arr, v_arr in anchors[-MAX_HISTORY_EPS:]:
        out.append(
            {
                "ep": int(ep_idx),
                "s": np.round(s_arr, 4).tolist(),
                "v": np.round(v_arr, 4).tolist(),
            }
        )
    return out


def deserialize_anchors(raw: Any) -> list[tuple[int, np.ndarray, np.ndarray]]:
    """Restore persisted motion anchors cleanly while ignoring malformed entries."""
    if not isinstance(raw, list):
        return []
    out: list[tuple[int, np.ndarray, np.ndarray]] = []
    for item in raw[-MAX_HISTORY_EPS:]:
        if not isinstance(item, dict) or "ep" not in item:
            continue
        s_arr = np.asarray(item.get("s", []), dtype=np.float64)
        v_arr = np.asarray(item.get("v", []), dtype=np.float64)
        if s_arr.ndim == 2 and v_arr.shape == s_arr.shape and s_arr.shape[0] >= 3:
            out.append((int(item["ep"]), s_arr, v_arr))
    return out
