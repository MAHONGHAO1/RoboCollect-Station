"""Native LeRobot v2.1 DatasetSink with streaming PyAV encoding and atomic staging commit."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .lerobot_v21_meta import (
    CHUNKS_SIZE,
    DATA_PATH_TEMPLATE,
    VIDEO_PATH_TEMPLATE,
    atomic_write_text,
    build_info_json,
    compute_episode_stats,
    ensure_task_index,
    read_jsonl,
    rebuild_sha256_manifest,
    write_jsonl,
)
from .protocol import DatasetSink, EpisodeAllocation, SinkJobConfig, StagedEpisodeWriter
from .video_encoder import CameraEncoder, RunningImageStats


class _LeRobotV21StagedWriter(StagedEpisodeWriter):
    """Per-episode streaming writer operating inside staging_dir."""

    def __init__(self, job: SinkJobConfig) -> None:
        self._job = job
        self._staging = Path(job.staging_dir)
        self._staging.mkdir(parents=True, exist_ok=True)
        self._encoders = {
            cam.key: CameraEncoder(self._staging / f"{cam.key}.mp4", cam.width, cam.height, cam.fps)
            for cam in job.adapter_info.cameras
        }
        self._img_stats = {cam.key: RunningImageStats() for cam in job.adapter_info.cameras}
        self._timestamps: list[float] = []
        self._states: list[np.ndarray] = []
        self._actions: list[np.ndarray] = []

    def write_step(
        self,
        timestamp_s: float,
        state: np.ndarray,
        action: np.ndarray,
        images: dict[str, np.ndarray],
    ) -> None:
        self._timestamps.append(float(timestamp_s))
        self._states.append(state)
        self._actions.append(action)
        for cam_key, encoder in self._encoders.items():
            rgb = images[cam_key]
            encoder.write_frame(rgb)
            self._img_stats[cam_key].update(rgb)

    def finalize_staging(self) -> dict[str, Any]:
        self.close()
        count = len(self._timestamps)
        if count == 0:
            raise ValueError("Zero frames recorded")
        alloc = self._job.allocation
        frame_arr = np.arange(count, dtype=np.int64)
        ep_arr = np.full(count, alloc.episode_index, dtype=np.int64)
        g_end = alloc.global_index_start + count
        global_arr = np.arange(alloc.global_index_start, g_end, dtype=np.int64)
        task_arr = np.full(count, alloc.task_index, dtype=np.int64)
        ts_arr = np.asarray(self._timestamps, dtype=np.float64)
        state_arr = np.stack(self._states, axis=0).astype(np.float32)
        action_arr = np.stack(self._actions, axis=0).astype(np.float32)

        table = pa.table(
            {
                "episode_index": pa.array(ep_arr, type=pa.int64()),
                "frame_index": pa.array(frame_arr, type=pa.int64()),
                "timestamp": pa.array(ts_arr, type=pa.float64()),
                "observation.state": pa.array(state_arr.tolist(), type=pa.list_(pa.float32())),
                "action": pa.array(action_arr.tolist(), type=pa.list_(pa.float32())),
                "index": pa.array(global_arr, type=pa.int64()),
                "task_index": pa.array(task_arr, type=pa.int64()),
            }
        )
        pq.write_table(table, self._staging / "episode.parquet")
        ep_stats = compute_episode_stats(
            episode_index=alloc.episode_index,
            states=state_arr,
            actions=action_arr,
            timestamps=ts_arr,
            frame_indices=frame_arr,
            global_indices=global_arr,
            task_indices=task_arr,
            camera_channel_stats={k: v.finalize() for k, v in self._img_stats.items()},
        )
        codec = next(iter(self._encoders.values())).codec_name if self._encoders else "h264"
        return {"frame_count": count, "episode_stats": ep_stats, "video_codec": codec}

    def close(self) -> None:
        for encoder in self._encoders.values():
            encoder.close()


def _declared_cameras(info: dict[str, Any]) -> list[str]:
    features = info.get("features") or {}
    return [
        key
        for key, spec in features.items()
        if isinstance(spec, dict) and spec.get("dtype") == "video"
    ]


def _episode_parquet_rel(ep_idx: int) -> str:
    return DATA_PATH_TEMPLATE.format(episode_chunk=ep_idx // CHUNKS_SIZE, episode_index=ep_idx)


def _episode_video_rel(cam: str, ep_idx: int) -> str:
    return VIDEO_PATH_TEMPLATE.format(
        episode_chunk=ep_idx // CHUNKS_SIZE, video_key=cam, episode_index=ep_idx
    )


class LeRobotV21Sink(DatasetSink):
    """Builtin LeRobot v2.1 storage sink compatible with RoboData Workbench."""

    @property
    def sink_id(self) -> str:
        return "lerobot_v21"

    @property
    def label(self) -> str:
        return "LeRobot v2.1 (Atomic Episode Layout)"

    def next_allocation(self, dataset_root: Path, task_prompt: str) -> EpisodeAllocation:
        episodes = read_jsonl(dataset_root / "meta" / "episodes.jsonl")
        global_start = sum(int(ep.get("length", 0)) for ep in episodes)
        task_idx, _ = ensure_task_index(dataset_root, task_prompt)
        return EpisodeAllocation(
            episode_index=len(episodes),
            global_index_start=global_start,
            task_index=task_idx,
        )

    def open_staging(self, job: SinkJobConfig) -> StagedEpisodeWriter:
        return _LeRobotV21StagedWriter(job)

    def commit_staged(
        self,
        dataset_root: Path,
        staging_dir: Path,
        job: SinkJobConfig,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        ep_idx = job.allocation.episode_index
        data_rel = _episode_parquet_rel(ep_idx)
        target_pq = dataset_root / data_rel
        target_pq.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(staging_dir / "episode.parquet"), str(target_pq))

        moved_videos: dict[str, str] = {}
        for cam in job.adapter_info.cameras:
            vid_rel = _episode_video_rel(cam.key, ep_idx)
            target_vid = dataset_root / vid_rel
            target_vid.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(staging_dir / f"{cam.key}.mp4"), str(target_vid))
            moved_videos[cam.key] = vid_rel

        task = job.task_prompt.strip() or "default_task"
        _, tasks = ensure_task_index(dataset_root, task)
        episodes = read_jsonl(dataset_root / "meta" / "episodes.jsonl")
        ep_stats = read_jsonl(dataset_root / "meta" / "episodes_stats.jsonl")
        frame_count = int(payload["frame_count"])
        episodes.append({"episode_index": ep_idx, "tasks": [task], "length": frame_count})
        ep_stats.append(payload["episode_stats"])

        total_frames = sum(int(item["length"]) for item in episodes)
        info = build_info_json(
            adapter_info=job.adapter_info,
            total_episodes=len(episodes),
            total_frames=total_frames,
            total_tasks=len(tasks),
            video_codec=str(payload.get("video_codec", "h264")),
        )
        write_jsonl(dataset_root / "meta" / "tasks.jsonl", tasks)
        write_jsonl(dataset_root / "meta" / "episodes.jsonl", episodes)
        write_jsonl(dataset_root / "meta" / "episodes_stats.jsonl", ep_stats)
        atomic_write_text(
            dataset_root / "meta" / "info.json",
            json.dumps(info, indent=2, ensure_ascii=False) + "\n",
        )
        manifest = rebuild_sha256_manifest(dataset_root)
        shutil.rmtree(staging_dir, ignore_errors=True)
        return {
            "episode_index": ep_idx,
            "length": frame_count,
            "task": task,
            "data_path": data_rel,
            "video_paths": moved_videos,
            "total_episodes": len(episodes),
            "total_frames": total_frames,
            "manifest_files": len(manifest),
        }

    def discard_last(self, dataset_root: Path) -> dict[str, Any]:
        ep_path = dataset_root / "meta" / "episodes.jsonl"
        episodes = read_jsonl(ep_path)
        if not episodes:
            return {"discarded": False, "reason": "No committed episodes to discard"}
        ep_idx = int(episodes.pop()["episode_index"])
        info_path = dataset_root / "meta" / "info.json"
        info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.is_file() else {}
        cameras = _declared_cameras(info)

        pq_file = dataset_root / _episode_parquet_rel(ep_idx)
        if pq_file.is_file():
            pq_file.unlink()
        for cam in cameras:
            vp = dataset_root / _episode_video_rel(cam, ep_idx)
            if vp.is_file():
                vp.unlink()

        stats_rows = [
            r
            for r in read_jsonl(dataset_root / "meta" / "episodes_stats.jsonl")
            if int(r.get("episode_index", -1)) != ep_idx
        ]
        write_jsonl(ep_path, episodes)
        write_jsonl(dataset_root / "meta" / "episodes_stats.jsonl", stats_rows)
        sync_path = dataset_root / "meta" / "sync_audit.jsonl"
        if sync_path.is_file():
            sync_rows = [
                r for r in read_jsonl(sync_path) if int(r.get("episode_index", -1)) != ep_idx
            ]
            write_jsonl(sync_path, sync_rows)
        if info:
            info["total_episodes"] = len(episodes)
            info["total_frames"] = sum(int(e["length"]) for e in episodes)
            info["total_videos"] = len(episodes) * len(cameras)
            info["splits"] = {"train": f"0:{len(episodes)}"}
            atomic_write_text(info_path, json.dumps(info, indent=2, ensure_ascii=False) + "\n")
        rebuild_sha256_manifest(dataset_root)
        return {"discarded": True, "episode_index": ep_idx, "remaining_episodes": len(episodes)}

    def list_episodes(self, dataset_root: Path) -> list[dict[str, Any]]:
        episodes = read_jsonl(dataset_root / "meta" / "episodes.jsonl")
        info_path = dataset_root / "meta" / "info.json"
        info = json.loads(info_path.read_text(encoding="utf-8")) if info_path.is_file() else {}
        cameras = _declared_cameras(info)
        rows: list[dict[str, Any]] = []
        for item in episodes:
            ep_idx = int(item["episode_index"])
            pq_p = dataset_root / _episode_parquet_rel(ep_idx)
            size_b = pq_p.stat().st_size if pq_p.is_file() else 0
            for cam in cameras:
                vp = dataset_root / _episode_video_rel(cam, ep_idx)
                if vp.is_file():
                    size_b += vp.stat().st_size
            rows.append(
                {
                    "episode_index": ep_idx,
                    "length": int(item.get("length", 0)),
                    "tasks": list(item.get("tasks") or []),
                    "size_kb": round(size_b / 1024.0, 1),
                    "cameras": len(cameras),
                    "fps": int(info.get("fps", 30)),
                }
            )
        return rows
