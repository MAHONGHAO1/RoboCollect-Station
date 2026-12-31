"""Data contracts and tuned thresholds for RoboCollect's built-in capture-time QC kernel."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np

TrafficLight = Literal["green", "yellow", "red"]
Severity = Literal["ok", "warn", "fail"]
CoordMode = Literal["explicit_xy", "builtin_fk", "desk_calibrated", "polar_sector"]


@dataclass(frozen=True)
class QCThresholds:
    """Deterministic thresholds keeping single-episode capture QC under 1 second on CPU."""

    min_frames: int = 5
    short_episode_warn_frames: int = 12
    max_drop_ratio: float = 0.01
    max_drop_gap: int = 2
    max_sync_skew_ms: float = 20.0
    spike_mad_k: float = 9.0
    spike_min_abs: float = 0.45
    stall_range_eps: float = 5e-3
    idle_warn_ratio: float = 0.40
    idle_fail_ratio: float = 0.70
    mid_hesitation_warn: float = 0.35
    mid_hesitation_fail: float = 0.60
    jitter_warn: float = 0.55
    jitter_fail: float = 0.80
    dark_luma_fail: float = 12.0
    bright_luma_fail: float = 244.0
    freeze_ratio_fail: float = 0.60
    blur_lap_fail: float = 3.5
    blur_lap_warn: float = 12.0
    occlusion_block_fail: float = 0.45
    occlusion_block_warn: float = 0.35
    conflict_cos_thresh: float = -0.60
    conflict_state_dist: float = 0.45
    conflict_phase_window: float = 0.42
    conflict_min_hits: int = 3


@dataclass(frozen=True)
class CheckFinding:
    """One actionable QC finding emitted by Checks 1-5."""

    rule_id: str
    category: str
    severity: Severity
    summary_zh: str
    summary_en: str
    metrics: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "category": self.category,
            "severity": self.severity,
            "summary_zh": self.summary_zh,
            "summary_en": self.summary_en,
            "metrics": dict(self.metrics),
        }


@dataclass
class EpisodeSample:
    """Unified in-memory view of one episode for both Watch Mode and Managed Capture."""

    episode_index: int
    task: str
    fps: int
    timestamps_s: np.ndarray
    state: np.ndarray
    action: np.ndarray
    joint_names: tuple[str, ...] = ()
    sampled_frames: dict[str, list[np.ndarray]] = field(default_factory=dict)
    camera_keys: tuple[str, ...] = ()
    sync_audit: dict[str, Any] | None = None
    source_path: str = ""
    robot_type: str = ""


@dataclass(frozen=True)
class CoverageSnapshot:
    """Current task's physical workspace 8x8 heatmap and cold-zone direction."""

    task: str
    mode: CoordMode
    grid: list[list[int]]
    coverage_pct: float
    active_cells: int
    total_cells: int
    cold_cell: tuple[int, int]
    cold_zone_zh: str
    cold_zone_en: str
    episode_count: int
    conflict_episodes: list[int] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "task": self.task,
            "mode": self.mode,
            "grid": [list(row) for row in self.grid],
            "coverage_pct": round(self.coverage_pct, 1),
            "active_cells": self.active_cells,
            "total_cells": self.total_cells,
            "cold_cell": [int(self.cold_cell[0]), int(self.cold_cell[1])],
            "cold_zone_zh": self.cold_zone_zh,
            "cold_zone_en": self.cold_zone_en,
            "episode_count": self.episode_count,
            "conflict_episodes": list(self.conflict_episodes),
        }


@dataclass
class EpisodeQCReport:
    """Final per-episode traffic-light verdict persisted to qc_ledger.jsonl."""

    episode_index: int
    task: str
    light: TrafficLight
    score: int
    elapsed_ms: float
    headline_zh: str
    headline_en: str
    findings: list[CheckFinding]
    coverage_delta: int
    conflict_with: list[int]
    evaluated_at_iso: str
    source_path: str = ""
    forced_override: bool = False
    override_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "episode_index": int(self.episode_index),
            "task": self.task,
            "light": self.light,
            "score": int(self.score),
            "elapsed_ms": round(float(self.elapsed_ms), 2),
            "headline_zh": self.headline_zh,
            "headline_en": self.headline_en,
            "findings": [f.to_dict() for f in self.findings],
            "coverage_delta": int(self.coverage_delta),
            "conflict_with": [int(i) for i in self.conflict_with],
            "evaluated_at_iso": self.evaluated_at_iso,
            "source_path": self.source_path,
            "forced_override": bool(self.forced_override),
            "override_reason": self.override_reason,
        }
