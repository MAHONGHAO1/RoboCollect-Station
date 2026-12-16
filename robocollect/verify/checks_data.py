"""Per-episode Parquet invariants: row count, indices, task references, and timestamp grid."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq

from .report import VerifyReport

TIMESTAMP_TOLERANCE_S = 1e-4


@dataclass(frozen=True)
class EpisodeExpectation:
    """What episodes.jsonl / tasks.jsonl / info.json say one episode must look like."""

    episode_index: int
    length: int
    global_start: int
    fps: float
    task_indices: frozenset[int]


def _column(table: Any, name: str) -> np.ndarray | None:
    if name not in table.column_names:
        return None
    return np.asarray(table.column(name).to_numpy())


def _check_indices(
    table: Any, exp: EpisodeExpectation, report: VerifyReport
) -> np.ndarray | None:
    ep = exp.episode_index
    rows = int(table.num_rows)
    frame_idx = _column(table, "frame_index")
    ep_col = _column(table, "episode_index")
    if frame_idx is None or not np.array_equal(frame_idx, np.arange(rows)):
        report.add("frame_index_invalid", "frame_index is not 0..L-1", episode_index=ep)
        frame_idx = None
    if ep_col is None or not np.all(ep_col == ep):
        report.add("frame_index_invalid", f"episode_index column != {ep}", episode_index=ep)
    global_idx = _column(table, "index")
    expected_global = np.arange(exp.global_start, exp.global_start + rows)
    if global_idx is None or not np.array_equal(global_idx, expected_global):
        report.add(
            "global_index_invalid",
            f"index column must be {exp.global_start}..{exp.global_start + rows - 1}",
            episode_index=ep,
        )
    return frame_idx


def _check_tasks(table: Any, exp: EpisodeExpectation, report: VerifyReport) -> None:
    task_col = _column(table, "task_index")
    if task_col is None:
        report.add("task_index_invalid", "task_index column missing", exp.episode_index)
        return
    unknown = sorted({int(v) for v in task_col.tolist()} - set(exp.task_indices))
    if unknown:
        report.add(
            "task_index_invalid", f"task_index {unknown} not in tasks.jsonl", exp.episode_index
        )


def _check_timestamps(
    table: Any, frame_idx: np.ndarray | None, exp: EpisodeExpectation, report: VerifyReport
) -> None:
    ts = _column(table, "timestamp")
    if ts is None:
        report.add("timestamp_grid", "timestamp column missing", exp.episode_index)
        return
    grid_basis = frame_idx if frame_idx is not None else np.arange(int(table.num_rows))
    err = np.abs(ts.astype(np.float64) - grid_basis.astype(np.float64) / exp.fps)
    bad = np.nonzero(err > TIMESTAMP_TOLERANCE_S)[0]
    if bad.size:
        first = int(bad[0])
        report.add(
            "timestamp_grid",
            f"{bad.size} row(s) off the 1/fps grid; first at row {first} "
            f"(ts={float(ts[first]):.6f}, expected {float(grid_basis[first]) / exp.fps:.6f}, "
            f"max_err={float(err.max()):.6f}s)",
            exp.episode_index,
        )


def check_parquet(path: Path, exp: EpisodeExpectation, report: VerifyReport) -> None:
    """Validate one episode Parquet file against its declared expectation."""
    ep = exp.episode_index
    if not path.is_file():
        report.add("parquet_missing", f"{path.name} not found", episode_index=ep)
        return
    try:
        table = pq.read_table(path)
    except Exception as exc:
        report.add("parquet_missing", f"{path.name} unreadable: {exc}", episode_index=ep)
        return
    if int(table.num_rows) != exp.length:
        report.add(
            "length_mismatch",
            f"parquet rows={table.num_rows}, episodes.jsonl length={exp.length}",
            episode_index=ep,
        )
    frame_idx = _check_indices(table, exp, report)
    _check_tasks(table, exp, report)
    _check_timestamps(table, frame_idx, exp, report)
