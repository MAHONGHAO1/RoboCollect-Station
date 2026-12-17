"""Native LeRobot v2.1 DatasetSink with streaming PyAV encoding and crash-safe staged commit."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from .commit_plan import STAGING_DIR_NAME, CommitPlan, run_commit
from .lerobot_v21_commit import plan_discard_last, plan_episode_commit
from .lerobot_v21_meta import (
    compute_episode_stats,
    declared_cameras,
    ensure_task_index,
    episode_parquet_rel,
    episode_video_rel,
    read_info,
    read_jsonl,
)
from .lerobot_v21_sweep import sweep_unreferenced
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

    def plan_commit(
        self,
        dataset_root: Path,
        staging_dir: Path,
        job: SinkJobConfig,
        payload: dict[str, Any],
    ) -> CommitPlan | None:
        return plan_episode_commit(dataset_root, staging_dir, job, payload)

    def commit_staged(
        self,
        dataset_root: Path,
        staging_dir: Path,
        job: SinkJobConfig,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        plan = plan_episode_commit(dataset_root, staging_dir, job, payload)
        return run_commit(dataset_root, staging_dir, plan, wal_base={"run_id": job.run_id})

    def discard_last(self, dataset_root: Path) -> dict[str, Any]:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        run_id = f"discard_{stamp}_{uuid.uuid4().hex[:6]}"
        staging_dir = dataset_root / STAGING_DIR_NAME / run_id
        plan = plan_discard_last(dataset_root, staging_dir)
        if plan is None:
            return {"discarded": False, "reason": "No committed episodes to discard"}
        staging_dir.mkdir(parents=True, exist_ok=True)
        return run_commit(dataset_root, staging_dir, plan, wal_base={"run_id": run_id})

    def quarantine_unreferenced(self, dataset_root: Path, dest_dir: Path) -> list[str]:
        return sweep_unreferenced(dataset_root, dest_dir)

    def list_episodes(self, dataset_root: Path) -> list[dict[str, Any]]:
        episodes = read_jsonl(dataset_root / "meta" / "episodes.jsonl")
        info = read_info(dataset_root)
        cameras = declared_cameras(info)
        rows: list[dict[str, Any]] = []
        for item in episodes:
            ep_idx = int(item["episode_index"])
            pq_p = dataset_root / episode_parquet_rel(ep_idx)
            size_b = pq_p.stat().st_size if pq_p.is_file() else 0
            for cam in cameras:
                vp = dataset_root / episode_video_rel(cam, ep_idx)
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
