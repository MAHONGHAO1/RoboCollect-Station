"""Low-level LeRobot v3.0 chunk MP4 concatenation and metadata writers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq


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


def write_v3_meta_files(
    out_dir: Path,
    info: dict[str, Any],
    merged: pa.Table,
    ep_meta_rows: list[dict[str, Any]],
    task_to_idx: dict[str, int],
    global_idx: int,
) -> None:
    """Write v3.0 episodes/tasks parquet, stats.json, and info.json."""
    (out_dir / "meta" / "episodes" / "chunk-000").mkdir(parents=True, exist_ok=True)
    pq.write_table(
        pa.Table.from_pylist(ep_meta_rows),
        out_dir / "meta" / "episodes" / "chunk-000" / "file-000.parquet",
    )
    task_rows = [{"task_index": idx, "task": name} for name, idx in task_to_idx.items()]
    pq.write_table(pa.Table.from_pylist(task_rows), out_dir / "meta" / "tasks.parquet")

    state_arr = np.asarray(merged.column("observation.state").to_pylist(), dtype=np.float64)
    action_arr = np.asarray(merged.column("action").to_pylist(), dtype=np.float64)
    stats = {
        "observation.state": {
            "min": state_arr.min(axis=0).tolist(),
            "max": state_arr.max(axis=0).tolist(),
            "mean": state_arr.mean(axis=0).tolist(),
            "std": state_arr.std(axis=0).tolist(),
            "count": [int(state_arr.shape[0])],
        },
        "action": {
            "min": action_arr.min(axis=0).tolist(),
            "max": action_arr.max(axis=0).tolist(),
            "mean": action_arr.mean(axis=0).tolist(),
            "std": action_arr.std(axis=0).tolist(),
            "count": [int(action_arr.shape[0])],
        },
    }
    (out_dir / "meta" / "stats.json").write_text(
        json.dumps(stats, indent=2) + "\n", encoding="utf-8"
    )
    v3_info = {
        **info,
        "codebase_version": "v3.0",
        "total_episodes": len(ep_meta_rows),
        "total_frames": global_idx,
        "total_tasks": len(task_to_idx),
        "data_path": "data/chunk-{chunk_index:03d}/file-{file_index:03d}.parquet",
        "video_path": "videos/{video_key}/chunk-{chunk_index:03d}/file-{file_index:03d}.mp4",
    }
    (out_dir / "meta" / "info.json").write_text(
        json.dumps(v3_info, indent=2) + "\n", encoding="utf-8"
    )
