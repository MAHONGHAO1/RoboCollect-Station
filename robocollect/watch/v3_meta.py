"""Read-only LeRobot v3.0 episode metadata parser (tasks + per-episode MP4 time ranges)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq


@dataclass(frozen=True)
class V3EpisodeMeta:
    """Resolved task name and per-camera video path/timestamp ranges for one v3.0 episode."""

    task: str = "v3_task"
    video_paths: dict[str, Path] = field(default_factory=dict)
    video_ranges: dict[str, tuple[float, float]] = field(default_factory=dict)


def _load_v3_tasks(root: Path) -> dict[int, str]:
    tasks_pq = root / "meta" / "tasks.parquet"
    if not tasks_pq.is_file():
        return {}
    try:
        tbl = pq.read_table(tasks_pq)
        out: dict[int, str] = {}
        for row in tbl.to_pylist():
            if "task_index" not in row:
                continue
            name = row.get("task") or row.get("__index_level_0__")
            if name is not None:
                out[int(row["task_index"])] = str(name)
        return out
    except Exception:
        return {}


def _resolve_row_task(row: dict[str, Any], task_map: dict[int, str]) -> str:
    raw_tasks = row.get("tasks")
    if isinstance(raw_tasks, list) and raw_tasks:
        return str(raw_tasks[0])
    if isinstance(raw_tasks, str) and raw_tasks:
        return raw_tasks
    if "task_index" in row and row["task_index"] is not None:
        return task_map.get(int(row["task_index"]), "v3_task")
    return "v3_task"


def load_v30_episode_meta(root: Path, cam_keys: list[str]) -> dict[int, V3EpisodeMeta]:
    """Load per-episode tasks and per-camera video chunk paths & timestamp windows (read-only)."""
    ep_dir = root / "meta" / "episodes"
    if not ep_dir.is_dir():
        return {}
    task_map = _load_v3_tasks(root)
    result: dict[int, V3EpisodeMeta] = {}
    for pq_path in sorted(ep_dir.rglob("*.parquet")):
        try:
            rows = pq.read_table(pq_path).to_pylist()
        except Exception:
            continue
        for row in rows:
            if "episode_index" not in row:
                continue
            ep_idx = int(row["episode_index"])
            vids: dict[str, Path] = {}
            ranges: dict[str, tuple[float, float]] = {}
            for cam in cam_keys:
                c_idx = row.get(f"videos/{cam}/chunk_index")
                f_idx = row.get(f"videos/{cam}/file_index")
                t0 = row.get(f"videos/{cam}/from_timestamp")
                t1 = row.get(f"videos/{cam}/to_timestamp")
                if c_idx is not None and f_idx is not None:
                    chunk_dir = f"chunk-{int(c_idx):03d}"
                    vp = root / "videos" / cam / chunk_dir / f"file-{int(f_idx):03d}.mp4"
                    if vp.is_file():
                        vids[cam] = vp
                if t0 is not None and t1 is not None:
                    ranges[cam] = (float(t0), float(t1))
            result[ep_idx] = V3EpisodeMeta(
                task=_resolve_row_task(row, task_map),
                video_paths=vids,
                video_ranges=ranges,
            )
    return result
