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
_NUMERIC_META_COLS = ("timestamp", "frame_index", "episode_index", "index", "task_index")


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
    data = np.asarray(arr, dtype=np.float64)
    if data.ndim == 1:
        data = data.reshape(-1, 1)
    n = int(data.shape[0])
    width = int(data.shape[1]) if data.ndim >= 2 else 1
    if n == 0:
        zeros = [0.0] * width
        return {
            "min": zeros, "max": zeros, "mean": zeros, "std": zeros, "count": [0],
            "q01": zeros, "q10": zeros, "q50": zeros, "q90": zeros, "q99": zeros,
        }
    out: dict[str, Any] = {
        "min": data.min(axis=0).tolist(),
        "max": data.max(axis=0).tolist(),
        "mean": data.mean(axis=0).tolist(),
        "std": data.std(axis=0).tolist(),
        "count": [n],
    }
    for label, q in (("q01", 1), ("q10", 10), ("q50", 50), ("q90", 90), ("q99", 99)):
        out[label] = np.percentile(data, q, axis=0).tolist()
    return out


def _sample_video_channel_stats(mp4_path: Path, max_samples: int = 16) -> dict[str, Any]:
    samples: list[np.ndarray] = []
    if mp4_path.is_file():
        with av.open(str(mp4_path)) as container:
            frames = [f.to_ndarray(format="rgb24") for f in container.decode(video=0)]
        if frames:
            k = min(max_samples, len(frames))
            idxs = np.linspace(0, len(frames) - 1, k).round().astype(int)
            samples = [frames[int(i)].astype(np.float64) / 255.0 for i in np.unique(idxs)]
    if not samples:
        z = [[[0.0]], [[0.0]], [[0.0]]]
        return {"min": z, "max": z, "mean": z, "std": z, "count": [0]}
    stack = np.stack(samples, axis=0)  # (N, H, W, 3)
    axes = (0, 1, 2)
    return {
        "min": np.min(stack, axis=axes).reshape(3, 1, 1).tolist(),
        "max": np.max(stack, axis=axes).reshape(3, 1, 1).tolist(),
        "mean": np.mean(stack, axis=axes).reshape(3, 1, 1).tolist(),
        "std": np.std(stack, axis=axes).reshape(3, 1, 1).tolist(),
        "count": [len(samples)],
    }


def _aggregate_camera_stats(
    src_dir: Path | None,
    out_dir: Path,
    cam_keys: list[str],
    kept_old_indices: set[int] | None,
) -> dict[str, dict[str, Any]]:
    ep_stats_by_cam: dict[str, list[dict[str, Any]]] = {c: [] for c in cam_keys}
    stats_jsonl = (src_dir / "meta" / "episodes_stats.jsonl") if src_dir is not None else None
    if stats_jsonl is not None and stats_jsonl.is_file():
        for line in stats_jsonl.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            ep_idx = int(row.get("episode_index", -1))
            if kept_old_indices is not None and ep_idx not in kept_old_indices:
                continue
            st_map = row.get("stats") or {}
            for cam in cam_keys:
                if isinstance(st_map.get(cam), dict):
                    ep_stats_by_cam[cam].append(st_map[cam])

    result: dict[str, dict[str, Any]] = {}
    for cam in cam_keys:
        entries = ep_stats_by_cam[cam]
        if not entries:
            mp4 = out_dir / "videos" / cam / "chunk-000" / "file-000.mp4"
            result[cam] = _sample_video_channel_stats(mp4)
            continue
        raw_counts = [max(1, int((e.get("count") or [1])[0])) for e in entries]
        counts = np.array(raw_counts, dtype=np.float64)
        total_n = float(counts.sum())
        means = np.stack([np.asarray(e["mean"], dtype=np.float64) for e in entries], axis=0)
        stds = np.stack([np.asarray(e["std"], dtype=np.float64) for e in entries], axis=0)
        mins = np.stack([np.asarray(e["min"], dtype=np.float64) for e in entries], axis=0)
        maxs = np.stack([np.asarray(e["max"], dtype=np.float64) for e in entries], axis=0)
        w = counts.reshape((-1,) + (1,) * (means.ndim - 1)) / total_n
        g_mean = np.sum(w * means, axis=0)
        g_var = np.sum(w * (stds * stds + (means - g_mean) ** 2), axis=0)
        result[cam] = {
            "min": np.min(mins, axis=0).tolist(),
            "max": np.max(maxs, axis=0).tolist(),
            "mean": g_mean.tolist(),
            "std": np.sqrt(np.maximum(0.0, g_var)).tolist(),
            "count": [int(total_n)],
        }
    return result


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
    *,
    src_dir: Path | None = None,
    kept_old_indices: set[int] | None = None,
) -> None:
    """Write v3.0 episodes/tasks parquet, complete stats.json, and clean info.json."""
    (out_dir / "meta" / "episodes" / "chunk-000").mkdir(parents=True, exist_ok=True)
    pq.write_table(
        pa.Table.from_pylist(ep_meta_rows),
        out_dir / "meta" / "episodes" / "chunk-000" / "file-000.parquet",
    )
    _write_v3_tasks_parquet(out_dir, task_to_idx)

    stats: dict[str, Any] = {}
    for col in ("observation.state", "action", *_NUMERIC_META_COLS):
        if col in merged.column_names:
            arr = np.asarray(merged.column(col).to_pylist(), dtype=np.float64)
            stats[col] = _feature_stats(arr)

    raw_features = info.get("features")
    features: dict[str, Any] = raw_features if isinstance(raw_features, dict) else {}
    cam_keys = [
        k for k, v in features.items() if isinstance(v, dict) and v.get("dtype") == "video"
    ]
    stats.update(_aggregate_camera_stats(src_dir, out_dir, cam_keys, kept_old_indices))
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
