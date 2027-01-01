"""Low-level LeRobot v3.0 chunk MP4 concatenation and metadata writers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

_V21_ONLY_INFO_KEYS = ("generator", "total_chunks", "total_videos")


def concat_videos_to_v3(
    src_videos: list[Path], dst_mp4: Path, fps: int
) -> list[tuple[float, float]]:
    """Concatenate per-episode MP4 streams into one clean v3.0 chunk MP4 with exact timestamps."""
    dst_mp4.parent.mkdir(parents=True, exist_ok=True)
    ranges: list[tuple[float, float]] = []
    if not src_videos:
        return ranges
    with av.open(str(src_videos[0])) as probe:
        vs = probe.streams.video[0]
        width, height = vs.width, vs.height

    frame_cursor = 0
    with av.open(str(dst_mp4), mode="w") as out_c:
        out_s = out_c.add_stream("h264", rate=fps)
        out_s.width = width
        out_s.height = height
        out_s.pix_fmt = "yuv420p"
        for src in src_videos:
            start_s = frame_cursor / float(fps)
            with av.open(str(src)) as in_c:
                for frame in in_c.decode(video=0):
                    rgb = frame.to_ndarray(format="rgb24")
                    vf = av.VideoFrame.from_ndarray(rgb, format="rgb24")
                    for pkt in out_s.encode(vf):
                        out_c.mux(pkt)
                    frame_cursor += 1
            end_s = frame_cursor / float(fps)
            ranges.append((round(start_s, 6), round(end_s, 6)))
        for pkt in out_s.encode():
            out_c.mux(pkt)
    return ranges


def _feature_stats(arr: np.ndarray) -> dict[str, Any]:
    out: dict[str, Any] = {
        "min": arr.min(axis=0).tolist(),
        "max": arr.max(axis=0).tolist(),
        "mean": arr.mean(axis=0).tolist(),
        "std": arr.std(axis=0).tolist(),
        "count": [int(arr.shape[0])],
    }
    for label, q in (("q01", 1), ("q10", 10), ("q50", 50), ("q90", 90), ("q99", 99)):
        out[label] = np.percentile(arr, q, axis=0).tolist()
    return out


def _write_v3_tasks_parquet(out_dir: Path, task_to_idx: dict[str, int]) -> None:
    """Write ``meta/tasks.parquet`` with pandas named index ``task`` matching LeRobot v3.0."""
    ordered = sorted(task_to_idx.items(), key=lambda kv: kv[1])
    tbl = pa.table(
        {
            "task_index": pa.array([idx for _, idx in ordered], type=pa.int64()),
            "task": pa.array([name for name, _ in ordered], type=pa.string()),
        }
    )
    pandas_meta = {
        "index_columns": ["task"],
        "column_indexes": [],
        "columns": [
            {
                "name": "task_index",
                "field_name": "task_index",
                "pandas_type": "int64",
                "numpy_type": "int64",
                "metadata": None,
            },
            {
                "name": "task",
                "field_name": "task",
                "pandas_type": "unicode",
                "numpy_type": "object",
                "metadata": None,
            },
        ],
        "creator": {"library": "pyarrow", "version": pa.__version__},
        "pandas_version": "2.2.0",
    }
    tbl = tbl.replace_schema_metadata({b"pandas": json.dumps(pandas_meta).encode("utf-8")})
    pq.write_table(tbl, out_dir / "meta" / "tasks.parquet")


def write_v3_meta_files(
    out_dir: Path,
    info: dict[str, Any],
    merged: pa.Table,
    ep_meta_rows: list[dict[str, Any]],
    task_to_idx: dict[str, int],
    global_idx: int,
) -> None:
    """Write v3.0 episodes/tasks parquet, stats.json (with quantiles), and clean info.json."""
    (out_dir / "meta" / "episodes" / "chunk-000").mkdir(parents=True, exist_ok=True)
    pq.write_table(
        pa.Table.from_pylist(ep_meta_rows),
        out_dir / "meta" / "episodes" / "chunk-000" / "file-000.parquet",
    )
    _write_v3_tasks_parquet(out_dir, task_to_idx)

    state_arr = np.asarray(merged.column("observation.state").to_pylist(), dtype=np.float64)
    action_arr = np.asarray(merged.column("action").to_pylist(), dtype=np.float64)
    stats = {
        "observation.state": _feature_stats(state_arr),
        "action": _feature_stats(action_arr),
    }
    (out_dir / "meta" / "stats.json").write_text(
        json.dumps(stats, indent=2) + "\n", encoding="utf-8"
    )
    base_info = {k: v for k, v in info.items() if k not in _V21_ONLY_INFO_KEYS}
    v3_info = {
        **base_info,
        "codebase_version": "v3.0",
        "total_episodes": len(ep_meta_rows),
        "total_frames": global_idx,
        "total_tasks": len(task_to_idx),
        "chunks_size": int(base_info.get("chunks_size", 1000) or 1000),
        "data_files_size_in_mb": 100,
        "video_files_size_in_mb": 500,
        "splits": {"train": f"0:{len(ep_meta_rows)}"},
        "data_path": "data/chunk-{chunk_index:03d}/file-{file_index:03d}.parquet",
        "video_path": "videos/{video_key}/chunk-{chunk_index:03d}/file-{file_index:03d}.mp4",
    }
    (out_dir / "meta" / "info.json").write_text(
        json.dumps(v3_info, indent=2) + "\n", encoding="utf-8"
    )
