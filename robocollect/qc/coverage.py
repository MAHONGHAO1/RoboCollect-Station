"""Check 5: incremental 8x8 physical workspace coverage tracker and action-conflict alert."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from .kinematics import DeskBounds, extract_desk_xy, load_desk_bounds, save_desk_bounds
from .types import CheckFinding, CoordMode, CoverageSnapshot, EpisodeSample, QCThresholds

GRID_SIZE = 8
_ANCHORS_PER_EP = 12
_MAX_HISTORY_EPS = 120


def _cell_direction_labels(row: int, col: int) -> tuple[str, str]:
    vert_zh, vert_en = (
        ("后方", "back") if row < 3 else (("前方", "front") if row >= 5 else ("中排", "mid"))
    )
    horz_zh, horz_en = (
        ("左侧", "left") if col < 3 else (("右侧", "right") if col >= 5 else ("中央", "center"))
    )
    if vert_en == "mid" and horz_en == "center":
        return "桌面中央区域", "desk center"
    if vert_en == "mid":
        return f"桌面{horz_zh}", f"desk {horz_en}"
    if horz_en == "center":
        return f"桌面{vert_zh}中央", f"{vert_en}-center"
    return f"桌面{horz_zh[0]}{vert_zh[0]}角", f"{vert_en}-{horz_en} corner"


def _pick_cold_cell(grid: list[list[int]]) -> tuple[int, int]:
    arr = np.asarray(grid, dtype=np.int64)
    total = int(np.sum(arr))
    if total == 0:
        return (3, 3)
    # Prefer interior cells (1..6) so operators are guided inside reachable tabletop bounds
    inner = arr[1 : GRID_SIZE - 1, 1 : GRID_SIZE - 1]
    min_val = int(np.min(inner))
    zeros = np.argwhere(inner == min_val)
    if zeros.size == 0:
        return (3, 3)
    # Pick the cold cell farthest from the current density centroid to boost spread
    ys, xs = np.nonzero(arr)
    cy, cx = float(np.mean(ys)), float(np.mean(xs))
    best_rc = (int(zeros[0][0]) + 1, int(zeros[0][1]) + 1)
    best_dist = -1.0
    for r0, c0 in zeros:
        r, c = int(r0) + 1, int(c0) + 1
        dist = (r - cy) ** 2 + (c - cx) ** 2
        if dist > best_dist:
            best_dist = dist
            best_rc = (r, c)
    return best_rc


def _normalize_xy_to_grid(
    xy: np.ndarray, mode: CoordMode, bounds: list[float] | None
) -> tuple[np.ndarray, list[float]]:
    if mode == "desk_calibrated":
        return np.clip(xy, 0.0, 1.0), [0.0, 1.0, 0.0, 1.0]
    if bounds is None:
        xmin, xmax = float(np.min(xy[:, 0])), float(np.max(xy[:, 0]))
        ymin, ymax = float(np.min(xy[:, 1])), float(np.max(xy[:, 1]))
        pad_x = max((xmax - xmin) * 0.25, 0.08)
        pad_y = max((ymax - ymin) * 0.25, 0.08)
        bounds = [xmin - pad_x, xmax + pad_x, ymin - pad_y, ymax + pad_y]
    else:
        bounds = [
            min(bounds[0], float(np.min(xy[:, 0]))),
            max(bounds[1], float(np.max(xy[:, 0]))),
            min(bounds[2], float(np.min(xy[:, 1]))),
            max(bounds[3], float(np.max(xy[:, 1]))),
        ]
    nx = np.clip((xy[:, 0] - bounds[0]) / max(bounds[1] - bounds[0], 1e-4), 0.0, 1.0)
    ny = np.clip((xy[:, 1] - bounds[2]) / max(bounds[3] - bounds[2], 1e-4), 0.0, 1.0)
    return np.column_stack([nx, ny]), bounds


def _sample_motion_anchors(state: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    s = np.asarray(state, dtype=np.float64)
    if s.ndim == 1:
        s = s[:, None]
    if s.shape[0] < 6 or s.shape[1] == 0:
        return np.zeros((0, 1), dtype=np.float64), np.zeros((0, 1), dtype=np.float64)
    h = min(3, max(1, s.shape[0] // 8))
    base = s[:-h]
    vel = s[h:] - s[:-h]
    n_pick = min(_ANCHORS_PER_EP, base.shape[0])
    pick = np.unique(np.linspace(0, base.shape[0] - 1, n_pick).round().astype(int))
    return base[pick], vel[pick]


def _detect_conflicts(
    new_s: np.ndarray,
    new_v: np.ndarray,
    history: list[tuple[int, np.ndarray, np.ndarray]],
    th: QCThresholds,
) -> list[int]:
    if new_s.shape[0] < 3 or not history:
        return []
    dim = new_s.shape[1]
    all_s = np.vstack([new_s] + [h[1] for h in history if h[1].shape[1] == dim])
    s_std = np.maximum(np.std(all_s, axis=0), 1e-3)
    new_sn = new_s / s_std
    new_vn = new_v / np.maximum(np.linalg.norm(new_v, axis=1, keepdims=True), 1e-5)
    new_mag = np.linalg.norm(new_v, axis=1)

    conflicts: list[int] = []
    for prev_idx, prev_s, prev_v in history:
        if prev_s.shape[1] != dim or prev_s.shape[0] < 3:
            continue
        prev_sn = prev_s / s_std
        prev_vn = prev_v / np.maximum(np.linalg.norm(prev_v, axis=1, keepdims=True), 1e-5)
        prev_mag = np.linalg.norm(prev_v, axis=1)
        diff_sn = new_sn[:, None, :] - prev_sn[None, :, :]
        dists = np.linalg.norm(diff_sn, axis=2) / np.sqrt(float(dim))
        cos_mat = new_vn @ prev_vn.T
        moving = (new_mag[:, None] > 0.02) & (prev_mag[None, :] > 0.02)
        opposing = (dists < th.conflict_state_dist) & (cos_mat < th.conflict_cos_thresh) & moving
        hits = int(np.sum(opposing))
        if hits >= th.conflict_min_hits:
            conflicts.append(prev_idx)
    return conflicts


@dataclass
class _TaskCoverageState:
    mode: CoordMode = "polar_sector"
    bounds: list[float] | None = None
    grid: list[list[int]] = field(
        default_factory=lambda: [[0] * GRID_SIZE for _ in range(GRID_SIZE)]
    )
    episode_count: int = 0
    seen_episodes: set[int] = field(default_factory=set)
    anchors: list[tuple[int, np.ndarray, np.ndarray]] = field(default_factory=list)


class CoverageTracker:
    """Thread-safe incremental workspace heatmap and same-task conflict detector."""

    def __init__(self, *, state_dir: Path | None = None) -> None:
        self._lock = threading.Lock()
        self._state_dir = state_dir
        self._desk_bounds: DeskBounds | None = (
            load_desk_bounds(state_dir / "desk_bounds.json") if state_dir is not None else None
        )
        self._tasks: dict[str, _TaskCoverageState] = {}
        if state_dir is not None:
            self._load_state(state_dir / "coverage_state.json")

    def set_desk_bounds(self, bounds: DeskBounds) -> dict[str, Any]:
        with self._lock:
            self._desk_bounds = bounds
            if self._state_dir is not None:
                save_desk_bounds(self._state_dir / "desk_bounds.json", bounds)
            return bounds.to_dict()

    def get_desk_bounds(self) -> dict[str, Any] | None:
        with self._lock:
            return self._desk_bounds.to_dict() if self._desk_bounds is not None else None

    def reset(self, task: str | None = None) -> None:
        with self._lock:
            if task is None:
                self._tasks.clear()
            else:
                self._tasks.pop(task, None)
            self._persist_locked()

    def snapshot(self, task: str = "") -> CoverageSnapshot:
        with self._lock:
            if not task and self._tasks:
                task = next(iter(reversed(self._tasks)))
            st = self._tasks.get(task)
            if st is None:
                empty = [[0] * GRID_SIZE for _ in range(GRID_SIZE)]
                return CoverageSnapshot(
                    task=task, mode="polar_sector", grid=empty, coverage_pct=0.0,
                    active_cells=0, total_cells=GRID_SIZE * GRID_SIZE,
                    cold_cell=(3, 3), cold_zone_zh="桌面中央区域", cold_zone_en="desk center",
                    episode_count=0,
                )
            return self._build_snapshot_locked(task, st, [])

    def _build_snapshot_locked(
        self, task: str, st: _TaskCoverageState, conflicts: list[int]
    ) -> CoverageSnapshot:
        active = sum(1 for row in st.grid for v in row if v > 0)
        total = GRID_SIZE * GRID_SIZE
        cold = _pick_cold_cell(st.grid)
        zh, en = _cell_direction_labels(cold[0], cold[1])
        return CoverageSnapshot(
            task=task, mode=st.mode, grid=[list(r) for r in st.grid],
            coverage_pct=(active / float(total)) * 100.0, active_cells=active,
            total_cells=total, cold_cell=cold, cold_zone_zh=zh, cold_zone_en=en,
            episode_count=st.episode_count, conflict_episodes=conflicts,
        )

    def update(
        self, sample: EpisodeSample, th: QCThresholds
    ) -> tuple[int, list[int], CoverageSnapshot, list[CheckFinding]]:
        """Update task grid with one episode and emit coverage / action-conflict findings."""
        xy, mode = extract_desk_xy(sample, desk_bounds=self._desk_bounds)
        anchors_s, anchors_v = _sample_motion_anchors(sample.state)
        task = sample.task or "default_task"

        with self._lock:
            st = self._tasks.setdefault(task, _TaskCoverageState(mode=mode))
            st.mode = mode
            conflicts = _detect_conflicts(anchors_s, anchors_v, st.anchors, th)
            new_cells = 0
            if xy.shape[0] > 0:
                norm_xy, st.bounds = _normalize_xy_to_grid(xy, mode, st.bounds)
                cols = np.clip((norm_xy[:, 0] * GRID_SIZE).astype(int), 0, GRID_SIZE - 1)
                rows = np.clip(((1.0 - norm_xy[:, 1]) * GRID_SIZE).astype(int), 0, GRID_SIZE - 1)
                visited = set(zip(rows.tolist(), cols.tolist(), strict=True))
                for r, c in visited:
                    if st.grid[r][c] == 0:
                        new_cells += 1
                    st.grid[r][c] += 1
            if sample.episode_index not in st.seen_episodes:
                st.seen_episodes.add(sample.episode_index)
                st.episode_count += 1
                if anchors_s.shape[0] >= 3:
                    st.anchors.append((sample.episode_index, anchors_s, anchors_v))
                    if len(st.anchors) > _MAX_HISTORY_EPS:
                        st.anchors = st.anchors[-_MAX_HISTORY_EPS:]
            snap = self._build_snapshot_locked(task, st, conflicts)
            self._persist_locked()

        findings: list[CheckFinding] = []
        if conflicts:
            first_c = conflicts[0]
            findings.append(
                CheckFinding(
                    rule_id="action_conflict",
                    category="coverage",
                    severity="warn",
                    summary_zh=f"与第 #{first_c} 条同位姿动作方向相反，容易把策略训懵",
                    summary_en=f"Opposing action direction vs episode #{first_c} at similar state",
                    metrics={"conflict_episodes": conflicts[:5]},
                )
            )
        return new_cells, conflicts, snap, findings

    def _persist_locked(self) -> None:
        if self._state_dir is None:
            return
        self._state_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            t: {
                "mode": st.mode,
                "bounds": st.bounds,
                "grid": st.grid,
                "episode_count": st.episode_count,
                "seen_episodes": sorted(st.seen_episodes),
            }
            for t, st in self._tasks.items()
        }
        (self._state_dir / "coverage_state.json").write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )

    def _load_state(self, path: Path) -> None:
        if not path.is_file():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        for task, item in raw.items():
            if not isinstance(item, dict) or not isinstance(item.get("grid"), list):
                continue
            self._tasks[str(task)] = _TaskCoverageState(
                mode=item.get("mode", "polar_sector"),
                bounds=item.get("bounds"),
                grid=item["grid"],
                episode_count=int(item.get("episode_count", 0)),
                seen_episodes=set(int(i) for i in item.get("seen_episodes", [])),
            )
