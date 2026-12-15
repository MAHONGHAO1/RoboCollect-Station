"""Process-isolated streaming LeRobot v2.1 writer subprocess (spawn-safe, bounded memory)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from fractions import Fraction
import json
import multiprocessing as mp
import os
from pathlib import Path
import queue
import time
from typing import Any

import av
import numpy as np
import psutil
import pyarrow as pa
import pyarrow.parquet as pq

from ..adapters.protocol import AdapterInfo
from .file_lock import dataset_lock
from .lerobot_v21 import commit_staged_episode, compute_episode_stats


@dataclass(frozen=True)
class WriterJobConfig:
    """Picklable configuration passed to the spawned writer subprocess."""

    run_id: str
    dataset_root: str
    staging_dir: str
    adapter_info: AdapterInfo
    episode_index: int
    global_index_start: int
    task_index: int
    task_prompt: str
    slow_disk_delay_ms: float = 0.0


class _RunningImageStats:
    """O(1)-memory running channel statistics for LeRobot episodes_stats.jsonl."""

    def __init__(self) -> None:
        self.count = 0
        self.c_min = np.full(3, np.inf, dtype=np.float64)
        self.c_max = np.full(3, -np.inf, dtype=np.float64)
        self.c_sum = np.zeros(3, dtype=np.float64)
        self.c_sq = np.zeros(3, dtype=np.float64)

    def update(self, rgb: np.ndarray) -> None:
        # 4x strided float32 subsample cuts per-frame stats cost 16x while preserving channel distribution
        sampled = rgb[::4, ::4].astype(np.float32) * (1.0 / 255.0)
        pixels = sampled.reshape(-1, 3)
        self.c_min = np.minimum(self.c_min, pixels.min(axis=0))
        self.c_max = np.maximum(self.c_max, pixels.max(axis=0))
        self.c_sum += pixels.mean(axis=0, dtype=np.float64)
        self.c_sq += np.mean(pixels * pixels, axis=0, dtype=np.float64)
        self.count += 1

    def finalize(self) -> dict[str, Any]:
        if self.count == 0:
            zeros = [[[0.0]], [[0.0]], [[0.0]]]
            return {"min": zeros, "max": zeros, "mean": zeros, "std": zeros, "count": [0]}
        mean = self.c_sum / float(self.count)
        var = np.maximum(0.0, (self.c_sq / float(self.count)) - mean * mean)
        std = np.sqrt(var)
        return {
            "min": [[[float(v)]] for v in self.c_min],
            "max": [[[float(v)]] for v in self.c_max],
            "mean": [[[float(v)]] for v in mean],
            "std": [[[float(v)]] for v in std],
            "count": [int(self.count)],
        }


class _CameraEncoder:
    """Streaming PyAV H.264 encoder with explicit monotonic PTS and fixed 1/fps time_base."""

    def __init__(self, output_path: Path, width: int, height: int, fps: int) -> None:
        self._container = av.open(str(output_path), mode="w", format="mp4")
        self.codec_name = "h264"
        try:
            stream = self._container.add_stream("libx264", rate=fps)
            stream.options = {"preset": "ultrafast", "crf": "23"}
        except Exception:
            self.codec_name = "mpeg4"
            stream = self._container.add_stream("mpeg4", rate=fps)
        stream.width = int(width)
        stream.height = int(height)
        stream.pix_fmt = "yuv420p"
        stream.time_base = Fraction(1, int(fps))
        self._stream = stream
        self.frames_written = 0

    def write_frame(self, rgb: np.ndarray) -> None:
        frame = av.VideoFrame.from_ndarray(rgb, format="rgb24")
        frame.pts = self.frames_written
        for packet in self._stream.encode(frame):
            self._container.mux(packet)
        self.frames_written += 1

    def close(self) -> None:
        for packet in self._stream.encode():
            self._container.mux(packet)
        self._container.close()


def _write_wal(staging_dir: Path, payload: dict[str, Any]) -> None:
    wal_path = staging_dir / "wal.json"
    tmp = staging_dir / "wal.json.tmp"
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, wal_path)


def _write_parquet(
    path: Path,
    *,
    episode_index: int,
    global_index_start: int,
    task_index: int,
    timestamps: list[float],
    states: list[np.ndarray],
    actions: list[np.ndarray],
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    count = len(timestamps)
    frame_idx_arr = np.arange(count, dtype=np.int64)
    ep_idx_arr = np.full(count, episode_index, dtype=np.int64)
    global_idx_arr = np.arange(global_index_start, global_index_start + count, dtype=np.int64)
    task_idx_arr = np.full(count, task_index, dtype=np.int64)
    ts_arr = np.asarray(timestamps, dtype=np.float64)
    state_arr = np.stack(states, axis=0).astype(np.float32)
    action_arr = np.stack(actions, axis=0).astype(np.float32)

    table = pa.table(
        {
            "episode_index": pa.array(ep_idx_arr, type=pa.int64()),
            "frame_index": pa.array(frame_idx_arr, type=pa.int64()),
            "timestamp": pa.array(ts_arr, type=pa.float64()),
            "observation.state": pa.array(state_arr.tolist(), type=pa.list_(pa.float32())),
            "action": pa.array(action_arr.tolist(), type=pa.list_(pa.float32())),
            "index": pa.array(global_idx_arr, type=pa.int64()),
            "task_index": pa.array(task_idx_arr, type=pa.int64()),
        }
    )
    pq.write_table(table, path)
    return state_arr, action_arr, ts_arr, frame_idx_arr, global_idx_arr, task_idx_arr


def _writer_process_main(
    config: WriterJobConfig,
    frame_queue: Any,
    status_queue: Any,
) -> None:
    """Entry point executed inside the isolated spawned writer subprocess."""
    staging_dir = Path(config.staging_dir)
    dataset_root = Path(config.dataset_root)
    staging_dir.mkdir(parents=True, exist_ok=True)
    proc = psutil.Process(os.getpid())
    proc.cpu_percent(interval=None)

    _write_wal(
        staging_dir,
        {
            "run_id": config.run_id,
            "episode_index": config.episode_index,
            "pid": os.getpid(),
            "status": "writing",
            "started_at_iso": datetime.now(timezone.utc).isoformat(),
            "frames_written": 0,
        },
    )

    encoders: dict[str, _CameraEncoder] = {}
    img_stats: dict[str, _RunningImageStats] = {}
    for cam in config.adapter_info.cameras:
        encoders[cam.key] = _CameraEncoder(
            staging_dir / f"{cam.key}.mp4", cam.width, cam.height, cam.fps
        )
        img_stats[cam.key] = _RunningImageStats()

    timestamps: list[float] = []
    states: list[np.ndarray] = []
    actions: list[np.ndarray] = []
    slow_delay_s = max(0.0, float(config.slow_disk_delay_ms) / 1000.0)
    last_hb = time.monotonic()
    status_queue.put({"type": "ready", "pid": os.getpid()})

    try:
        while True:
            item = frame_queue.get()
            if item is None:
                break
            kind = item[0]
            if kind == "set_delay":
                slow_delay_s = max(0.0, float(item[1]) / 1000.0)
                continue
            if kind != "frame":
                continue

            _, ts_s, state_vec, action_vec, images_map = item
            timestamps.append(float(ts_s))
            states.append(state_vec)
            actions.append(action_vec)
            for cam_key, encoder in encoders.items():
                rgb = images_map[cam_key]
                encoder.write_frame(rgb)
                img_stats[cam_key].update(rgb)

            if slow_delay_s > 0.0:
                time.sleep(slow_delay_s)

            now = time.monotonic()
            if now - last_hb >= 0.15 or len(timestamps) % 10 == 0:
                last_hb = now
                rss_mb = proc.memory_info().rss / (1024 * 1024)
                cpu_pct = proc.cpu_percent(interval=None)
                try:
                    status_queue.put_nowait(
                        {
                            "type": "heartbeat",
                            "pid": os.getpid(),
                            "frames_written": len(timestamps),
                            "rss_mb": round(rss_mb, 2),
                            "cpu_pct": round(cpu_pct, 1),
                        }
                    )
                except queue.Full:
                    pass

        for encoder in encoders.values():
            encoder.close()

        if not timestamps:
            status_queue.put(
                {"type": "done", "ok": False, "error": "Zero frames recorded", "frames_written": 0}
            )
            return

        _write_wal(
            staging_dir,
            {
                "run_id": config.run_id,
                "episode_index": config.episode_index,
                "pid": os.getpid(),
                "status": "finalizing",
                "frames_written": len(timestamps),
            },
        )
        state_arr, action_arr, ts_arr, frame_arr, global_arr, task_arr = _write_parquet(
            staging_dir / "episode.parquet",
            episode_index=config.episode_index,
            global_index_start=config.global_index_start,
            task_index=config.task_index,
            timestamps=timestamps,
            states=states,
            actions=actions,
        )
        ep_stats = compute_episode_stats(
            episode_index=config.episode_index,
            states=state_arr,
            actions=action_arr,
            timestamps=ts_arr,
            frame_indices=frame_arr,
            global_indices=global_arr,
            task_indices=task_arr,
            camera_channel_stats={k: v.finalize() for k, v in img_stats.items()},
        )
        codec_name = next(iter(encoders.values())).codec_name if encoders else "h264"
        with dataset_lock(dataset_root):
            receipt = commit_staged_episode(
                dataset_root=dataset_root,
                staging_dir=staging_dir,
                adapter_info=config.adapter_info,
                episode_index=config.episode_index,
                task_prompt=config.task_prompt,
                frame_count=len(timestamps),
                episode_stats=ep_stats,
                video_codec=codec_name,
            )
        status_queue.put(
            {
                "type": "done",
                "ok": True,
                "frames_written": len(timestamps),
                "rss_mb": round(proc.memory_info().rss / (1024 * 1024), 2),
                "receipt": receipt,
            }
        )
    except Exception as exc:
        status_queue.put(
            {
                "type": "done",
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "frames_written": len(timestamps),
            }
        )


class IsolatedWriterHandle:
    """Parent-side controller managing a spawned writer subprocess and bounded IPC queue."""

    def __init__(self, config: WriterJobConfig, *, queue_capacity: int = 64) -> None:
        self.config = config
        self.queue_capacity = max(4, int(queue_capacity))
        ctx = mp.get_context("spawn")
        self._frame_queue: Any = ctx.Queue(maxsize=self.queue_capacity)
        self._status_queue: Any = ctx.Queue(maxsize=128)
        self._process = ctx.Process(
            target=_writer_process_main,
            args=(config, self._frame_queue, self._status_queue),
            daemon=True,
        )
        self.last_rss_mb: float = 0.0
        self.last_cpu_pct: float = 0.0
        self.frames_written: int = 0
        self.frames_enqueued: int = 0
        self.frames_dropped: int = 0
        self.max_queue_depth: int = 0
        self.done_payload: dict[str, Any] | None = None
        self._closed: bool = False

    def start(self, *, ready_timeout_s: float = 10.0) -> int:
        self._process.start()
        deadline = time.monotonic() + ready_timeout_s
        while time.monotonic() < deadline:
            if not self._process.is_alive():
                break
            try:
                msg = self._status_queue.get(timeout=0.05)
                if msg.get("type") == "ready":
                    break
            except queue.Empty:
                continue
        return int(self._process.pid or 0)

    @property
    def pid(self) -> int:
        return int(self._process.pid or 0)

    def is_alive(self) -> bool:
        return self._process.is_alive()

    def queue_depth(self) -> int:
        if self._closed:
            return 0
        try:
            depth = int(self._frame_queue.qsize())
        except (NotImplementedError, ValueError, OSError):
            depth = max(0, self.frames_enqueued - self.frames_written)
        self.max_queue_depth = max(self.max_queue_depth, depth)
        return depth

    def submit_frame(
        self,
        timestamp_s: float,
        state: np.ndarray,
        action: np.ndarray,
        images: dict[str, np.ndarray],
    ) -> bool:
        """Non-blocking bounded enqueue; returns False on full-queue backpressure."""
        if self._closed or not self._process.is_alive():
            return False
        try:
            self._frame_queue.put_nowait(("frame", timestamp_s, state, action, images))
            self.frames_enqueued += 1
            self.queue_depth()
            return True
        except (queue.Full, ValueError, OSError):
            self.frames_dropped += 1
            return False

    def set_slow_disk_delay(self, delay_ms: float) -> None:
        if self._closed or not self._process.is_alive():
            return
        try:
            self._frame_queue.put_nowait(("set_delay", float(delay_ms)))
        except (queue.Full, ValueError, OSError):
            pass

    def poll_status(self) -> dict[str, Any] | None:
        """Drain subprocess heartbeats without blocking the capture loop."""
        if self._closed:
            return None
        latest: dict[str, Any] | None = None
        while True:
            try:
                msg = self._status_queue.get_nowait()
            except (queue.Empty, ValueError, OSError):
                break
            latest = msg
            if msg.get("type") == "heartbeat":
                self.frames_written = int(msg.get("frames_written", self.frames_written))
                self.last_rss_mb = float(msg.get("rss_mb", self.last_rss_mb))
                self.last_cpu_pct = float(msg.get("cpu_pct", self.last_cpu_pct))
            elif msg.get("type") == "done":
                self.frames_written = int(msg.get("frames_written", self.frames_written))
                self.last_rss_mb = float(msg.get("rss_mb", self.last_rss_mb))
                self.done_payload = msg
        return latest

    def _close_queues(self) -> None:
        self._closed = True
        for q in (self._frame_queue, self._status_queue):
            try:
                q.cancel_join_thread()
            except Exception:
                pass
            try:
                q.close()
            except Exception:
                pass

    def kill_hard(self) -> None:
        """Simulate abrupt process crash (SIGKILL / TerminateProcess) for C3 chaos verification."""
        if self._process.is_alive():
            self._process.kill()
            self._process.join(timeout=3.0)
        self._close_queues()

    def finish(self, *, timeout_s: float = 30.0) -> dict[str, Any]:
        """Signal EOF, drain writer subprocess, and return final commit receipt."""
        if self._process.is_alive():
            deadline = time.monotonic() + min(5.0, timeout_s)
            while True:
                try:
                    self._frame_queue.put(None, timeout=0.2)
                    break
                except queue.Full:
                    self.poll_status()
                    if not self._process.is_alive() or time.monotonic() >= deadline:
                        break
        deadline = time.monotonic() + timeout_s
        while self.done_payload is None and time.monotonic() < deadline:
            self.poll_status()
            if not self._process.is_alive():
                self.poll_status()
                break
            time.sleep(0.05)
        self._process.join(timeout=2.0)
        self.poll_status()
        self._close_queues()
        if self.done_payload is not None:
            return self.done_payload
        return {
            "type": "done",
            "ok": False,
            "error": f"Writer exited unexpectedly (exitcode={self._process.exitcode})",
            "frames_written": self.frames_written,
        }
