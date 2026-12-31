"""Spawned writer subprocess entrypoint (isolated from parent-side IPC handle)."""

from __future__ import annotations

import contextlib
import importlib
import os
import queue
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, cast

import psutil

from ..sinks.commit_plan import run_commit, write_wal
from ..sinks.protocol import DatasetSink, SinkJobConfig, StagedEpisodeWriter
from ..sinks.registry import create_sink
from .drop_policy import REJECT_REASON, DropDecision, DropPolicy, GapFiller
from .file_lock import dataset_lock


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


@dataclass
class _DrainResult:
    """What the parent told the writer at EOF."""

    captured: int | None = None
    sidecars: dict[str, Any] = field(default_factory=dict)


def _parse_eof(item: Any) -> _DrainResult:
    if item is None or len(item) < 2:
        return _DrainResult()
    sidecars = item[2] if len(item) > 2 and isinstance(item[2], dict) else {}
    return _DrainResult(captured=int(item[1]), sidecars=sidecars)


def _drain_frames(
    frame_queue: Any,
    status_queue: Any,
    filler: GapFiller,
    proc: psutil.Process,
    initial_delay_ms: float,
) -> _DrainResult:
    slow_delay_s = max(0.0, float(initial_delay_ms) / 1000.0)
    last_hb = time.monotonic()

    while True:
        item = frame_queue.get()
        kind = item[0] if item is not None else "eof"
        if kind == "eof":
            return _parse_eof(item)
        if kind == "set_delay":
            slow_delay_s = max(0.0, float(item[1]) / 1000.0)
            continue
        if kind != "frame":
            continue
        _, step_idx, ts_s, state_vec, action_vec, images_map = item
        wrote = filler.on_frame(int(step_idx), float(ts_s), state_vec, action_vec, images_map)
        if wrote and slow_delay_s > 0.0:
            time.sleep(slow_delay_s)
        now = time.monotonic()
        if now - last_hb >= 0.15 or filler.received % 10 == 0:
            last_hb = now
            _emit_heartbeat(status_queue, proc, filler.rows)


def _rejected_payload(
    staged: StagedEpisodeWriter, job: SinkJobConfig, decision: DropDecision, rows: int
) -> dict[str, Any]:
    staged.close()
    write_wal(
        Path(job.staging_dir),
        {
            "run_id": job.run_id,
            "episode_index": job.allocation.episode_index,
            "pid": os.getpid(),
            "status": "rejected",
            "reason": REJECT_REASON,
            "captured_frames": decision.captured,
            "dropped_frames": decision.dropped,
        },
    )
    return {
        "type": "done",
        "ok": False,
        "reason": REJECT_REASON,
        "error": f"{decision.dropped}/{decision.captured} frames dropped "
        f"(longest gap {decision.max_gap}) exceeds the frame-drop policy",
        "dropped_frames": decision.dropped,
        "captured_frames": decision.captured,
        "max_gap": decision.max_gap,
        "frames_written": rows,
    }


def _episode_sidecars(sidecars: dict[str, Any], decision: DropDecision) -> dict[str, Any]:
    """Parent-supplied sidecars, with the drop-policy summary folded into the sync_audit row."""
    out = dict(sidecars)
    audit = out.get("sync_audit")
    if isinstance(audit, dict):
        out["sync_audit"] = {**audit, **decision.summary()}
    return out


def _commit(
    sink: DatasetSink, job: SinkJobConfig, payload: dict[str, Any], wal_base: dict[str, Any]
) -> dict[str, Any]:
    """Run the crash-safe WAL commit when the sink can plan it, else its legacy commit."""
    staging_dir = Path(job.staging_dir)
    dataset_root = Path(job.dataset_root)
    with dataset_lock(dataset_root):
        plan = sink.plan_commit(dataset_root, staging_dir, job, payload)
        if plan is None:
            return sink.commit_staged(dataset_root, staging_dir, job, payload)
        return run_commit(dataset_root, staging_dir, plan, wal_base=wal_base, crash_hooks=True)


def _finalize_and_commit(
    sink: DatasetSink,
    staged: StagedEpisodeWriter,
    job: SinkJobConfig,
    filler: GapFiller,
    drained: _DrainResult,
    proc: psutil.Process,
    *,
    frame_queue: Any = None,
    status_queue: Any = None,
    defer_commit: bool = False,
) -> dict[str, Any]:
    decision = filler.on_eof(drained.captured)
    frames_written = filler.rows
    if decision.rejected:
        return _rejected_payload(staged, job, decision, frames_written)
    if frames_written == 0:
        staged.close()
        return {"type": "done", "ok": False, "error": "Zero frames recorded", "frames_written": 0}
    wal_base = {
        "run_id": job.run_id,
        "episode_index": job.allocation.episode_index,
        "pid": os.getpid(),
    }
    write_wal(
        Path(job.staging_dir),
        {**wal_base, "status": "finalizing", "frames_written": frames_written},
    )
    payload = staged.finalize_staging()
    payload["sidecars"] = _episode_sidecars(drained.sidecars, decision)
    rss_mb = round(proc.memory_info().rss / (1024 * 1024), 2)
    if defer_commit and frame_queue is not None and status_queue is not None:
        write_wal(
            Path(job.staging_dir),
            {**wal_base, "status": "staged", "frames_written": frames_written},
        )
        status_queue.put(
            {
                "type": "staged",
                "ok": True,
                "deferred": True,
                "frames_written": frames_written,
                "rss_mb": rss_mb,
                "payload": payload,
                "wal_base": wal_base,
                "drop_summary": decision.summary(),
            }
        )
        cmd = frame_queue.get()
        if not cmd or cmd[0] != "commit":
            return {
                "type": "done",
                "ok": True,
                "deferred": True,
                "frames_written": frames_written,
                "rss_mb": rss_mb,
            }
    receipt = _commit(sink, job, payload, wal_base)
    return {
        "type": "done",
        "ok": True,
        "frames_written": frames_written,
        "rss_mb": rss_mb,
        "receipt": {**receipt, **decision.summary()},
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
    policy: DropPolicy,
    frame_queue: Any,
    status_queue: Any,
    defer_commit: bool = False,
) -> None:
    """Isolated spawn entrypoint decoupled from concrete dataset formats."""
    staging_dir = Path(job.staging_dir)
    staging_dir.mkdir(parents=True, exist_ok=True)
    proc = psutil.Process(os.getpid())
    proc.cpu_percent(interval=None)
    write_wal(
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
    filler = GapFiller(staged, fps=job.adapter_info.fps, policy=policy)
    status_queue.put({"type": "ready", "pid": os.getpid()})
    try:
        drained = _drain_frames(frame_queue, status_queue, filler, proc, initial_delay_ms)
        status_queue.put(
            _finalize_and_commit(
                sink, staged, job, filler, drained, proc,
                frame_queue=frame_queue, status_queue=status_queue, defer_commit=defer_commit,
            )
        )
    except Exception as exc:
        staged.close()
        status_queue.put(
            {
                "type": "done",
                "ok": False,
                "error": f"{type(exc).__name__}: {exc}",
                "frames_written": filler.rows,
            }
        )
