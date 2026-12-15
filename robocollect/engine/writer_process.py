"""Spawned writer subprocess entrypoint (isolated from parent-side IPC handle)."""

from __future__ import annotations

import contextlib
import importlib
import json
import os
import queue
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast

import psutil

from ..sinks.protocol import DatasetSink, SinkJobConfig, StagedEpisodeWriter
from ..sinks.registry import create_sink
from .file_lock import dataset_lock


def _write_wal(staging_dir: Path, payload: dict[str, Any]) -> None:
    wal_path = staging_dir / "wal.json"
    tmp = staging_dir / "wal.json.tmp"
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, wal_path)


def _emit_heartbeat(status_queue: Any, proc: psutil.Process, frames_written: int) -> None:
    rss_mb = proc.memory_info().rss / (1024 * 1024)
    cpu_pct = proc.cpu_percent(interval=None)
    with contextlib.suppress(queue.Full):
        status_queue.put_nowait(
            {
                "type": "heartbeat",
                "pid": os.getpid(),
                "frames_written": frames_written,
                "rss_mb": round(rss_mb, 2),
                "cpu_pct": round(cpu_pct, 1),
            }
        )


def _drain_frames(
    frame_queue: Any,
    status_queue: Any,
    staged: StagedEpisodeWriter,
    proc: psutil.Process,
    initial_delay_ms: float,
) -> int:
    frames_written = 0
    slow_delay_s = max(0.0, float(initial_delay_ms) / 1000.0)
    last_hb = time.monotonic()

    while True:
        item = frame_queue.get()
        if item is None:
            return frames_written
        kind = item[0]
        if kind == "set_delay":
            slow_delay_s = max(0.0, float(item[1]) / 1000.0)
            continue
        if kind != "frame":
            continue
        _, ts_s, state_vec, action_vec, images_map = item
        staged.write_step(float(ts_s), state_vec, action_vec, images_map)
        frames_written += 1
        if slow_delay_s > 0.0:
            time.sleep(slow_delay_s)
        now = time.monotonic()
        if now - last_hb >= 0.15 or frames_written % 10 == 0:
            last_hb = now
            _emit_heartbeat(status_queue, proc, frames_written)


def _finalize_and_commit(
    sink: DatasetSink,
    staged: StagedEpisodeWriter,
    job: SinkJobConfig,
    frames_written: int,
    proc: psutil.Process,
) -> dict[str, Any]:
    staging_dir = Path(job.staging_dir)
    dataset_root = Path(job.dataset_root)
    if frames_written == 0:
        staged.close()
        return {"type": "done", "ok": False, "error": "Zero frames recorded", "frames_written": 0}
    _write_wal(
        staging_dir,
        {
            "run_id": job.run_id,
            "episode_index": job.allocation.episode_index,
            "pid": os.getpid(),
            "status": "finalizing",
            "frames_written": frames_written,
        },
    )
    payload = staged.finalize_staging()
    with dataset_lock(dataset_root):
        receipt = sink.commit_staged(dataset_root, staging_dir, job, payload)
    return {
        "type": "done",
        "ok": True,
        "frames_written": frames_written,
        "rss_mb": round(proc.memory_info().rss / (1024 * 1024), 2),
        "receipt": receipt,
    }


def _resolve_sink(job: SinkJobConfig) -> DatasetSink:
    try:
        return create_sink(job.sink_id)
    except ValueError:
        if job.sink_factory_path and ":" in job.sink_factory_path:
            mod_name, _, attr = job.sink_factory_path.partition(":")
            mod = importlib.import_module(mod_name)
            factory = getattr(mod, attr)
            return cast(DatasetSink, factory())
        raise


def writer_process_main(
    job: SinkJobConfig,
    initial_delay_ms: float,
    frame_queue: Any,
    status_queue: Any,
) -> None:
    """Isolated spawn entrypoint decoupled from concrete dataset formats."""
    staging_dir = Path(job.staging_dir)
    staging_dir.mkdir(parents=True, exist_ok=True)
    proc = psutil.Process(os.getpid())
    proc.cpu_percent(interval=None)
    _write_wal(
        staging_dir,
        {
            "run_id": job.run_id,
            "episode_index": job.allocation.episode_index,
            "pid": os.getpid(),
            "status": "writing",
            "started_at_iso": datetime.now(timezone.utc).isoformat(),
            "frames_written": 0,
        },
    )
    sink = _resolve_sink(job)
    staged = sink.open_staging(job)
    status_queue.put({"type": "ready", "pid": os.getpid()})
    frames_written = 0
    try:
        frames_written = _drain_frames(frame_queue, status_queue, staged, proc, initial_delay_ms)
        status_queue.put(_finalize_and_commit(sink, staged, job, frames_written, proc))
    except Exception as exc:
        staged.close()
        status_queue.put(
            {
                "type": "done",
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "frames_written": frames_written,
            }
        )
