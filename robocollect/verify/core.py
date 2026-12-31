"""Orchestrates every LeRobot v2.1 dataset invariant check into one VerifyReport."""

from __future__ import annotations

from pathlib import Path

from .checks_data import EpisodeExpectation, check_parquet
from .checks_files import check_manifest, check_orphans, check_staging_leftover
from .checks_meta import (
    check_episode_sequence,
    check_info_totals,
    check_stats_coverage,
    episode_index_of,
    episode_length,
)
from .checks_video import check_video
from .layout import DatasetLayout, load_layout
from .report import VerifyReport


def _referenced_files(layout: DatasetLayout) -> dict[str, int]:
    refs: dict[str, int] = {}
    for row in layout.episodes:
        ep_idx = episode_index_of(row)
        if ep_idx < 0:
            continue
        refs[layout.parquet_rel(ep_idx)] = ep_idx
        for cam in layout.cameras:
            refs[layout.video_rel(cam, ep_idx)] = ep_idx
    return refs


def _check_episode_files(layout: DatasetLayout, report: VerifyReport, decode: bool) -> None:
    global_start = 0
    tasks = frozenset(layout.task_indices())
    for row in layout.episodes:
        ep_idx = episode_index_of(row)
        length = episode_length(row)
        if ep_idx >= 0 and length >= 0:
            exp = EpisodeExpectation(ep_idx, length, global_start, layout.fps, tasks)
            check_parquet(layout.root / layout.parquet_rel(ep_idx), exp, report)
            for cam in layout.cameras:
                check_video(
                    layout.root / layout.video_rel(cam, ep_idx),
                    camera=cam, episode_index=ep_idx, length=length, decode=decode, report=report,
                )
            report.episodes_checked += 1
        global_start += max(0, length)


def verify_dataset(
    root: Path, *, decode_videos: bool = True, check_hashes: bool = True
) -> VerifyReport:
    """Check a LeRobot v2.1 dataset directory against RoboCollect's committed-state invariants.

    ``decode_videos=False`` counts video frames from container metadata instead of decoding.
    ``check_hashes=False`` skips the sha256sums.json comparison. A ``.robocollect_staging/``
    leftover is reported in ``warnings`` and never flips ``ok``.
    """
    root = Path(root)
    report = VerifyReport(root=str(root))
    check_staging_leftover(root, report)
    layout = load_layout(root, report)
    if layout is None:
        return report
    check_episode_sequence(layout, report)
    check_info_totals(layout, report)
    check_stats_coverage(layout, report)
    _check_episode_files(layout, report, decode_videos)
    referenced = _referenced_files(layout)
    check_orphans(root, referenced, report)
    if check_hashes:
        check_manifest(root, referenced, report)
    return report
