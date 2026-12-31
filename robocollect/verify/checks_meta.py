"""Metadata-level invariants: episode index sequence, info.json totals, and stats coverage."""

from __future__ import annotations

from typing import Any

from .layout import DatasetLayout
from .report import VerifyReport


def episode_length(row: dict[str, Any]) -> int:
    """Return the declared episode length, or -1 when missing/invalid."""
    value = row.get("length")
    return value if isinstance(value, int) and value >= 0 else -1


def episode_index_of(row: dict[str, Any]) -> int:
    """Return the declared episode index, or -1 when missing/invalid."""
    value = row.get("episode_index")
    return value if isinstance(value, int) else -1


def check_episode_sequence(layout: DatasetLayout, report: VerifyReport) -> None:
    declared = [episode_index_of(row) for row in layout.episodes]
    expected = list(range(len(declared)))
    if declared != expected:
        first_bad = next(i for i, value in enumerate(declared) if value != i)
        report.add(
            "episode_index_gap",
            f"episodes.jsonl indices {declared[:20]} are not 0..{len(declared) - 1} in order",
            episode_index=declared[first_bad],
        )
    for row in layout.episodes:
        if episode_length(row) < 0:
            report.add(
                "length_mismatch",
                "episodes.jsonl row lacks a non-negative integer 'length'",
                episode_index=episode_index_of(row),
            )


def _expected_totals(layout: DatasetLayout) -> dict[str, Any]:
    n_eps = len(layout.episodes)
    return {
        "total_episodes": n_eps,
        "total_frames": sum(max(0, episode_length(row)) for row in layout.episodes),
        "total_videos": n_eps * len(layout.cameras),
        "total_tasks": len(layout.tasks),
    }


def check_info_totals(layout: DatasetLayout, report: VerifyReport) -> None:
    for key, expected in _expected_totals(layout).items():
        actual = layout.info.get(key)
        if actual != expected:
            report.add("info_totals_mismatch", f"info.json {key}={actual!r}, expected {expected}")
    splits = layout.info.get("splits")
    expected_split = f"0:{len(layout.episodes)}"
    actual_split = splits.get("train") if isinstance(splits, dict) else None
    if actual_split != expected_split:
        report.add(
            "info_totals_mismatch",
            f"info.json splits.train={actual_split!r}, expected {expected_split!r}",
        )


def check_stats_coverage(layout: DatasetLayout, report: VerifyReport) -> None:
    covered = {episode_index_of(row) for row in layout.stats}
    for row in layout.episodes:
        ep_idx = episode_index_of(row)
        if ep_idx not in covered:
            report.add(
                "stats_missing", "episodes_stats.jsonl has no entry", episode_index=ep_idx
            )
