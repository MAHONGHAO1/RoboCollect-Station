"""Atomic LeRobot v2.1 dataset writer, stats generator, SHA-256 manifest, and rollback ledger."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
from typing import Any

import numpy as np

from ..adapters.protocol import AdapterInfo
from ..version import APP_VERSION, LEROBOT_CODEBASE_VERSION

CHUNKS_SIZE = 1000
DATA_PATH_TEMPLATE = "data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet"
VIDEO_PATH_TEMPLATE = "videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4"


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, path)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    lines = [json.dumps(row, ensure_ascii=False) for row in rows]
    content = ("\n".join(lines) + "\n") if lines else ""
    _atomic_write_text(path, content)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _vector_stats(arr: np.ndarray) -> dict[str, Any]:
    data = np.asarray(arr, dtype=np.float64)
    return {
        "min": np.min(data, axis=0).tolist(),
        "max": np.max(data, axis=0).tolist(),
        "mean": np.mean(data, axis=0).tolist(),
        "std": np.std(data, axis=0).tolist(),
        "count": [int(data.shape[0])],
    }


def _scalar_stats(arr: np.ndarray) -> dict[str, Any]:
    data = np.asarray(arr, dtype=np.float64).reshape(-1, 1)
    return _vector_stats(data)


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
    """Build official LeRobot v2.1 per-episode stats entry required by RoboData & v3.0 converter."""
    stats: dict[str, Any] = {
        "action": _vector_stats(actions),
        "observation.state": _vector_stats(states),
        "timestamp": _scalar_stats(timestamps),
        "frame_index": _scalar_stats(frame_indices),
        "episode_index": _scalar_stats(np.full(len(frame_indices), episode_index, dtype=np.int64)),
        "index": _scalar_stats(global_indices),
        "task_index": _scalar_stats(task_indices),
    }
    for cam_key, cam_stat in camera_channel_stats.items():
        stats[cam_key] = cam_stat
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


def _ensure_task_index(dataset_root: Path, task_prompt: str) -> tuple[int, list[dict[str, Any]]]:
    tasks_path = dataset_root / "meta" / "tasks.jsonl"
    tasks = _read_jsonl(tasks_path)
    cleaned = task_prompt.strip() or "default_task"
    for item in tasks:
        if item.get("task") == cleaned:
            return int(item["task_index"]), tasks
    new_idx = len(tasks)
    tasks.append({"task_index": new_idx, "task": cleaned})
    return new_idx, tasks


def next_episode_allocation(dataset_root: Path, task_prompt: str) -> dict[str, int]:
    """Return next contiguous episode_index, global_index_start, and task_index (read-only)."""
    episodes = _read_jsonl(dataset_root / "meta" / "episodes.jsonl")
    next_ep = len(episodes)
    global_start = sum(int(ep.get("length", 0)) for ep in episodes)
    task_idx, _ = _ensure_task_index(dataset_root, task_prompt)
    return {
        "episode_index": next_ep,
        "global_index_start": global_start,
        "task_index": task_idx,
    }


def rebuild_sha256_manifest(dataset_root: Path) -> dict[str, str]:
    """Compute SHA-256 digests for all committed LeRobot data/video/meta files."""
    manifest: dict[str, str] = {}
    for folder in ("meta", "data", "videos"):
        base = dataset_root / folder
        if not base.is_dir():
            continue
        for file_path in sorted(base.rglob("*")):
            if file_path.is_file() and not file_path.name.endswith(".tmp"):
                rel = file_path.relative_to(dataset_root).as_posix()
                manifest[rel] = _sha256_file(file_path)
    _atomic_write_text(
        dataset_root / "sha256sums.json",
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
    )
    return manifest


def commit_staged_episode(
    *,
    dataset_root: Path,
    staging_dir: Path,
    adapter_info: AdapterInfo,
    episode_index: int,
    task_prompt: str,
    frame_count: int,
    episode_stats: dict[str, Any],
    video_codec: str = "h264",
) -> dict[str, Any]:
    """Atomically promote a verified staged episode into committed LeRobot v2.1 layout."""
    chunk = episode_index // CHUNKS_SIZE
    data_rel = DATA_PATH_TEMPLATE.format(episode_chunk=chunk, episode_index=episode_index)
    staged_parquet = staging_dir / "episode.parquet"
    if not staged_parquet.is_file():
        raise FileNotFoundError(f"Staged parquet missing: {staged_parquet}")

    target_parquet = dataset_root / data_rel
    target_parquet.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(staged_parquet), str(target_parquet))

    moved_videos: dict[str, str] = {}
    for cam in adapter_info.cameras:
        staged_video = staging_dir / f"{cam.key}.mp4"
        if not staged_video.is_file():
            raise FileNotFoundError(f"Staged video missing for {cam.key}: {staged_video}")
        vid_rel = VIDEO_PATH_TEMPLATE.format(
            episode_chunk=chunk, video_key=cam.key, episode_index=episode_index
        )
        target_video = dataset_root / vid_rel
        target_video.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staged_video), str(target_video))
        moved_videos[cam.key] = vid_rel

    cleaned_task = task_prompt.strip() or "default_task"
    _, tasks = _ensure_task_index(dataset_root, cleaned_task)
    episodes = _read_jsonl(dataset_root / "meta" / "episodes.jsonl")
    ep_stats = _read_jsonl(dataset_root / "meta" / "episodes_stats.jsonl")

    episodes.append(
        {
            "episode_index": int(episode_index),
            "tasks": [cleaned_task],
            "length": int(frame_count),
        }
    )
    ep_stats.append(episode_stats)

    total_frames = sum(int(item["length"]) for item in episodes)
    info = build_info_json(
        adapter_info=adapter_info,
        total_episodes=len(episodes),
        total_frames=total_frames,
        total_tasks=len(tasks),
        video_codec=video_codec,
    )

    _write_jsonl(dataset_root / "meta" / "tasks.jsonl", tasks)
    _write_jsonl(dataset_root / "meta" / "episodes.jsonl", episodes)
    _write_jsonl(dataset_root / "meta" / "episodes_stats.jsonl", ep_stats)
    _atomic_write_text(
        dataset_root / "meta" / "info.json",
        json.dumps(info, indent=2, ensure_ascii=False) + "\n",
    )
    manifest = rebuild_sha256_manifest(dataset_root)

    shutil.rmtree(staging_dir, ignore_errors=True)
    return {
        "episode_index": episode_index,
        "length": frame_count,
        "task": cleaned_task,
        "data_path": data_rel,
        "video_paths": moved_videos,
        "total_episodes": len(episodes),
        "total_frames": total_frames,
        "manifest_files": len(manifest),
    }


def discard_last_episode(dataset_root: Path) -> dict[str, Any]:
    """Atomically remove the most recently committed episode while keeping metadata consistent."""
    episodes_path = dataset_root / "meta" / "episodes.jsonl"
    episodes = _read_jsonl(episodes_path)
    if not episodes:
        return {"discarded": False, "reason": "No committed episodes to discard"}

    removed = episodes.pop()
    ep_idx = int(removed["episode_index"])
    chunk = ep_idx // CHUNKS_SIZE

    info_path = dataset_root / "meta" / "info.json"
    info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.is_file() else {}
    features = info.get("features") or {}
    cameras = [
        key for key, spec in features.items() if isinstance(spec, dict) and spec.get("dtype") == "video"
    ]

    parquet_path = dataset_root / DATA_PATH_TEMPLATE.format(
        episode_chunk=chunk, episode_index=ep_idx
    )
    if parquet_path.is_file():
        parquet_path.unlink()
    for cam in cameras:
        vid_path = dataset_root / VIDEO_PATH_TEMPLATE.format(
            episode_chunk=chunk, video_key=cam, episode_index=ep_idx
        )
        if vid_path.is_file():
            vid_path.unlink()

    stats_rows = [
        row
        for row in _read_jsonl(dataset_root / "meta" / "episodes_stats.jsonl")
        if int(row.get("episode_index", -1)) != ep_idx
    ]
    _write_jsonl(episodes_path, episodes)
    _write_jsonl(dataset_root / "meta" / "episodes_stats.jsonl", stats_rows)

    if info:
        total_frames = sum(int(ep["length"]) for ep in episodes)
        info["total_episodes"] = len(episodes)
        info["total_frames"] = total_frames
        info["total_videos"] = len(episodes) * len(cameras)
        info["splits"] = {"train": f"0:{len(episodes)}"}
        _atomic_write_text(info_path, json.dumps(info, indent=2, ensure_ascii=False) + "\n")

    rebuild_sha256_manifest(dataset_root)
    return {
        "discarded": True,
        "episode_index": ep_idx,
        "remaining_episodes": len(episodes),
    }


def list_committed_episodes(dataset_root: Path) -> list[dict[str, Any]]:
    """Read-only summary of committed episodes and their on-disk sizes."""
    episodes = _read_jsonl(dataset_root / "meta" / "episodes.jsonl")
    info_path = dataset_root / "meta" / "info.json"
    info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.is_file() else {}
    features = info.get("features") or {}
    cameras = [
        key for key, spec in features.items() if isinstance(spec, dict) and spec.get("dtype") == "video"
    ]

    result: list[dict[str, Any]] = []
    for item in episodes:
        ep_idx = int(item["episode_index"])
        chunk = ep_idx // CHUNKS_SIZE
        pq_path = dataset_root / DATA_PATH_TEMPLATE.format(episode_chunk=chunk, episode_index=ep_idx)
        size_bytes = pq_path.stat().st_size if pq_path.is_file() else 0
        for cam in cameras:
            vp = dataset_root / VIDEO_PATH_TEMPLATE.format(
                episode_chunk=chunk, video_key=cam, episode_index=ep_idx
            )
            if vp.is_file():
                size_bytes += vp.stat().st_size
        result.append(
            {
                "episode_index": ep_idx,
                "length": int(item.get("length", 0)),
                "tasks": list(item.get("tasks") or []),
                "size_kb": round(size_bytes / 1024.0, 1),
                "cameras": len(cameras),
                "fps": int(info.get("fps", 30)),
            }
        )
    return result
