"""LeRobot v2.1 metadata schema, layout paths, JSONL reading, and episode stats helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from ..adapters.protocol import AdapterInfo
from ..version import APP_VERSION, LEROBOT_CODEBASE_VERSION

CHUNKS_SIZE = 1000
DATA_PATH_TEMPLATE = "data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet"
VIDEO_PATH_TEMPLATE = (
    "videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4"
)


def episode_parquet_rel(ep_idx: int) -> str:
    return DATA_PATH_TEMPLATE.format(episode_chunk=ep_idx // CHUNKS_SIZE, episode_index=ep_idx)


def episode_video_rel(cam: str, ep_idx: int) -> str:
    return VIDEO_PATH_TEMPLATE.format(
        episode_chunk=ep_idx // CHUNKS_SIZE, video_key=cam, episode_index=ep_idx
    )


def declared_cameras(info: dict[str, Any]) -> list[str]:
    features = info.get("features") or {}
    return [
        key
        for key, spec in features.items()
        if isinstance(spec, dict) and spec.get("dtype") == "video"
    ]


def read_info(dataset_root: Path) -> dict[str, Any]:
    """Read meta/info.json; missing or unreadable yields an empty dict."""
    info_path = dataset_root / "meta" / "info.json"
    try:
        data = json.loads(info_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    """Read newline-delimited JSON objects from disk."""
    if not path.is_file():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _vector_stats(arr: np.ndarray) -> dict[str, Any]:
    data = np.asarray(arr, dtype=np.float64)
    return {
        "min": np.min(data, axis=0).tolist(),
        "max": np.max(data, axis=0).tolist(),
        "mean": np.mean(data, axis=0).tolist(),
        "std": np.std(data, axis=0).tolist(),
        "count": [int(data.shape[0])],
    }


def compute_episode_stats(
    *,
    episode_index: int,
    states: np.ndarray,
    actions: np.ndarray,
    timestamps: np.ndarray,
    frame_indices: np.ndarray,
    global_indices: np.ndarray,
    task_indices: np.ndarray,
    camera_channel_stats: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Build LeRobot v2.1 per-episode stats entry required by RoboData & v3.0 converter."""
    ep_col = np.full(len(frame_indices), episode_index, dtype=np.int64)
    stats: dict[str, Any] = {
        "action": _vector_stats(actions),
        "observation.state": _vector_stats(states),
        "timestamp": _vector_stats(timestamps.reshape(-1, 1)),
        "frame_index": _vector_stats(frame_indices.reshape(-1, 1)),
        "episode_index": _vector_stats(ep_col.reshape(-1, 1)),
        "index": _vector_stats(global_indices.reshape(-1, 1)),
        "task_index": _vector_stats(task_indices.reshape(-1, 1)),
    }
    stats.update(camera_channel_stats)
    return {"episode_index": int(episode_index), "stats": stats}


def build_info_json(
    *,
    adapter_info: AdapterInfo,
    total_episodes: int,
    total_frames: int,
    total_tasks: int,
    video_codec: str = "h264",
) -> dict[str, Any]:
    """Build standards-compliant LeRobot v2.1 meta/info.json."""
    total_chunks = max(1, (max(1, total_episodes) + CHUNKS_SIZE - 1) // CHUNKS_SIZE)
    features: dict[str, Any] = {
        "action": {
            "dtype": "float32",
            "shape": [adapter_info.action_dim],
            "names": list(adapter_info.joint_names[: adapter_info.action_dim]),
        },
        "observation.state": {
            "dtype": "float32",
            "shape": [adapter_info.state_dim],
            "names": list(adapter_info.joint_names[: adapter_info.state_dim]),
        },
    }
    for cam in adapter_info.cameras:
        features[cam.key] = {
            "dtype": "video",
            "shape": [cam.height, cam.width, 3],
            "names": ["height", "width", "channels"],
            "info": {
                "video.fps": float(cam.fps),
                "video.height": cam.height,
                "video.width": cam.width,
                "video.channels": 3,
                "video.codec": video_codec,
                "video.pix_fmt": "yuv420p",
                "video.is_depth_map": False,
                "has_audio": False,
            },
        }
    for col, dtype in (
        ("timestamp", "float64"),
        ("frame_index", "int64"),
        ("episode_index", "int64"),
        ("index", "int64"),
        ("task_index", "int64"),
    ):
        features[col] = {"dtype": dtype, "shape": [1], "names": None}

    return {
        "codebase_version": LEROBOT_CODEBASE_VERSION,
        "robot_type": adapter_info.robot_type,
        "total_episodes": int(total_episodes),
        "total_frames": int(total_frames),
        "total_tasks": int(total_tasks),
        "total_videos": int(total_episodes * len(adapter_info.cameras)),
        "total_chunks": int(total_chunks),
        "chunks_size": CHUNKS_SIZE,
        "fps": int(adapter_info.fps),
        "splits": {"train": f"0:{total_episodes}"},
        "data_path": DATA_PATH_TEMPLATE,
        "video_path": VIDEO_PATH_TEMPLATE,
        "features": features,
        "generator": {"name": "robocollect-station", "version": APP_VERSION},
    }


def ensure_task_index(dataset_root: Path, task_prompt: str) -> tuple[int, list[dict[str, Any]]]:
    """Lookup or append a task description in meta/tasks.jsonl."""
    tasks = read_jsonl(dataset_root / "meta" / "tasks.jsonl")
    cleaned = task_prompt.strip() or "default_task"
    for item in tasks:
        if item.get("task") == cleaned:
            return int(item["task_index"]), tasks
    new_idx = len(tasks)
    tasks.append({"task_index": new_idx, "task": cleaned})
    return new_idx, tasks
