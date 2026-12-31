"""Managed-mode 1-second capture QC gate, REVIEW_PENDING hold, and audited override."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq

from ..qc.checks_vision import sample_video_frames
from ..qc.kinematics import DeskBounds
from ..qc.runner import EpisodeQCEngine, append_qc_ledger, load_qc_ledger
from ..qc.types import EpisodeQCReport, EpisodeSample, QCThresholds
from ..sinks.commit_plan import run_commit, write_wal
from ..sinks.protocol import DatasetSink, SinkJobConfig
from .file_lock import dataset_lock
from .recovery import quarantine_staging_run
from .state_machine import InvalidStateError, SessionState, SessionStateMachine
from .writer_ipc import IsolatedWriterHandle


@dataclass
class _PendingReview:
    job: SinkJobConfig
    payload: dict[str, Any]
    wal_base: dict[str, Any]
    drop_summary: dict[str, Any]
    frames_written: int
    rss_mb: float
    sample: EpisodeSample
    report: EpisodeQCReport


def _read_staged_parquet(
    staging_dir: Path, state_dim: int, action_dim: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    state = np.zeros((0, state_dim), dtype=np.float32)
    action = np.zeros((0, action_dim), dtype=np.float32)
    ts = np.zeros(0, dtype=np.float64)
    pq_files = sorted(staging_dir.rglob("*.parquet"))
    if not pq_files:
        return state, action, ts
    tbl = pq.read_table(pq_files[0])
    if "observation.state" in tbl.column_names:
        state = np.asarray(tbl.column("observation.state").to_pylist(), dtype=np.float32)
    if "action" in tbl.column_names:
        action = np.asarray(tbl.column("action").to_pylist(), dtype=np.float32)
    if "timestamp" in tbl.column_names:
        ts = np.asarray(tbl.column("timestamp").to_pylist(), dtype=np.float64)
        if ts.size > 0:
            ts = ts - float(ts[0])
    return state, action, ts


def _sample_staged_videos(job: SinkJobConfig, staging_dir: Path) -> dict[str, list[np.ndarray]]:
    frames: dict[str, list[np.ndarray]] = {}
    for cam in job.adapter_info.cameras:
        matches = sorted(staging_dir.rglob(f"*{cam.key}*.mp4"))
        if not matches:
            short = cam.key.rsplit(".", 1)[-1]
            matches = sorted(staging_dir.rglob(f"*{short}*.mp4"))
        if matches:
            frames[cam.key] = sample_video_frames(matches[0], max_frames=10)
    if frames:
        return frames
    mp4s = sorted(staging_dir.rglob("*.mp4"))
    return {
        cam.key: sample_video_frames(mp4, max_frames=10)
        for cam, mp4 in zip(job.adapter_info.cameras, mp4s, strict=False)
    }


def _load_staged_sample(job: SinkJobConfig, payload: dict[str, Any]) -> EpisodeSample:
    staging_dir = Path(job.staging_dir)
    state, action, ts = _read_staged_parquet(
        staging_dir, job.adapter_info.state_dim, job.adapter_info.action_dim
    )
    frames = _sample_staged_videos(job, staging_dir)
    sidecars = payload.get("sidecars") if isinstance(payload.get("sidecars"), dict) else {}
    sync_audit = sidecars.get("sync_audit") if isinstance(sidecars, dict) else None
    return EpisodeSample(
        episode_index=job.allocation.episode_index,
        task=job.task_prompt,
        fps=job.adapter_info.fps,
        timestamps_s=ts,
        state=state,
        action=action,
        joint_names=job.adapter_info.joint_names,
        sampled_frames=frames,
        camera_keys=tuple(c.key for c in job.adapter_info.cameras),
        sync_audit=sync_audit if isinstance(sync_audit, dict) else None,
        source_path=str(staging_dir),
        robot_type=job.adapter_info.robot_type,
    )


def _commit_staged_plan(
    sink: DatasetSink,
    job: SinkJobConfig,
    payload: dict[str, Any],
    wal_base: dict[str, Any],
    *,
    crash_hooks: bool = False,
) -> dict[str, Any]:
    staging_dir = Path(job.staging_dir)
    dataset_root = Path(job.dataset_root)
    with dataset_lock(dataset_root):
        plan = sink.plan_commit(dataset_root, staging_dir, job, payload)
        if plan is None:
            return sink.commit_staged(dataset_root, staging_dir, job, payload)
        return run_commit(
            dataset_root, staging_dir, plan, wal_base=wal_base, crash_hooks=crash_hooks
        )


class ReviewGateManager:
    """Runs capture-time QC on staged episodes and enforces the REVIEW_PENDING red-light gate."""

    def __init__(
        self, dataset_root: Path, *, enabled: bool = True, thresholds: QCThresholds | None = None
    ) -> None:
        self._root = dataset_root
        self.enabled = enabled
        self._thresholds = thresholds or QCThresholds()
        self._state_dir = dataset_root / ".robocollect_qc"
        self._ledger_path = self._state_dir / "qc_ledger.jsonl"
        self._qc = EpisodeQCEngine(
            thresholds=self._thresholds, state_dir=self._state_dir, ledger_path=self._ledger_path
        )
        self._pending: _PendingReview | None = None
        self._last_report: dict[str, Any] | None = None

    def rebind_root(self, dataset_root: Path) -> None:
        self._root = dataset_root
        self._state_dir = dataset_root / ".robocollect_qc"
        self._ledger_path = self._state_dir / "qc_ledger.jsonl"
        self._qc = EpisodeQCEngine(
            thresholds=self._thresholds, state_dir=self._state_dir, ledger_path=self._ledger_path
        )
        self._pending = None
        self._last_report = None

    def clear_pending(self) -> None:
        self._pending = None

    def set_desk_bounds(self, corners: dict[str, list[float]]) -> dict[str, Any]:
        return self._qc.coverage.set_desk_bounds(DeskBounds.from_dict(corners))

    def reset_coverage(self, task: str | None = None) -> None:
        self._qc.coverage.reset(task=task)

    def state_dict(self, task: str) -> dict[str, Any]:
        return {
            "qc_gate_enabled": self.enabled,
            "latest_qc_report": self._last_report,
            "pending_review": self._pending.report.to_dict() if self._pending else None,
            "coverage": self._qc.coverage.snapshot(task).to_dict(),
            "desk_bounds": self._qc.coverage.get_desk_bounds(),
            "qc_ledger": load_qc_ledger(self._ledger_path, limit=40),
        }

    def _finish_child_commit(
        self,
        writer: IsolatedWriterHandle | None,
        sink: DatasetSink,
        job: SinkJobConfig,
        result: dict[str, Any],
        *,
        sm: SessionStateMachine,
        log_incident: Callable[[str, str], None],
    ) -> tuple[bool, dict[str, Any]]:
        if writer is not None:
            done = writer.complete_deferred(commit=True)
            if not done.get("ok"):
                sm.transition(SessionState.QUARANTINED, reason="finalize_failed")
                log_incident("finalize_failed", str(done.get("error", "writer crashed on commit")))
                return False, done
            return True, done
        receipt = _commit_staged_plan(
            sink, job, dict(result["payload"]), dict(result["wal_base"]), crash_hooks=False
        )
        drop_summary = dict(result.get("drop_summary") or {})
        return True, {
            "ok": True,
            "frames_written": int(result.get("frames_written", 0)),
            "rss_mb": float(result.get("rss_mb", 0.0)),
            "receipt": {**receipt, **drop_summary},
        }

    def settle_deferred(
        self,
        result: dict[str, Any],
        *,
        job: SinkJobConfig,
        sink: DatasetSink,
        sm: SessionStateMachine,
        bypass_red_block: bool,
        log_incident: Callable[[str, str], None],
        writer: IsolatedWriterHandle | None = None,
    ) -> dict[str, Any]:
        payload = dict(result["payload"])
        wal_base = dict(result["wal_base"])
        drop_summary = dict(result.get("drop_summary") or {})
        staging_dir = Path(job.staging_dir)
        if sink.sink_id != "lerobot_v21" and not list(staging_dir.rglob("*.parquet")):
            ok, done = self._finish_child_commit(
                writer, sink, job, result, sm=sm, log_incident=log_incident
            )
            if ok:
                sm.transition(SessionState.ARMED, reason="episode_committed")
            return done
        sample = _load_staged_sample(job, payload)
        report, cov = self._qc.evaluate(sample, persist=False, update_coverage=False)
        self._last_report = report.to_dict()

        if report.light == "red" and not bypass_red_block:
            if writer is not None:
                writer.complete_deferred(commit=False)
            write_wal(staging_dir, {**wal_base, "status": "review_pending", "qc_light": "red"})
            (staging_dir / "qc_report.json").write_text(
                json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            self._pending = _PendingReview(
                job=job, payload=payload, wal_base=wal_base, drop_summary=drop_summary,
                frames_written=int(result.get("frames_written", 0)),
                rss_mb=float(result.get("rss_mb", 0.0)), sample=sample, report=report,
            )
            sm.transition(SessionState.REVIEW_PENDING, reason="qc_red_pending_review")
            log_incident("qc_red_hold", report.headline_zh)
            return {
                "ok": False, "review_pending": True, "state": SessionState.REVIEW_PENDING.value,
                "frames_written": self._pending.frames_written, "rss_mb": self._pending.rss_mb,
                "qc_report": report.to_dict(), "coverage": cov.to_dict(),
            }

        ok, done = self._finish_child_commit(
            writer, sink, job, result, sm=sm, log_incident=log_incident
        )
        if not ok:
            return done
        if report.light != "red":
            cov = self._qc.commit_override_coverage(sample)
        append_qc_ledger(self._ledger_path, report)
        sm.transition(SessionState.ARMED, reason="episode_committed")
        return {**done, "qc_report": report.to_dict(), "coverage": cov.to_dict()}

    def discard_pending(
        self, *, sm: SessionStateMachine, log_incident: Callable[[str, str], None]
    ) -> dict[str, Any]:
        if sm.state != SessionState.REVIEW_PENDING or self._pending is None:
            raise InvalidStateError(f"No pending review episode in state {sm.state.value}")
        pending = self._pending
        self._pending = None
        quarantined = quarantine_staging_run(
            self._root, pending.job.run_id, reason="qc_red_discarded"
        )
        append_qc_ledger(self._ledger_path, pending.report)
        sm.transition(SessionState.ARMED, reason="qc_pending_discarded")
        log_incident("qc_red_discarded", f"Discarded episode #{pending.report.episode_index}")
        return {
            "ok": True, "discarded": True, "state": sm.state.value,
            "quarantined_run": quarantined.get("run_id", pending.job.run_id),
            "qc_report": pending.report.to_dict(),
        }

    def approve_pending(
        self, *, sink: DatasetSink, sm: SessionStateMachine, reason: str,
        log_incident: Callable[[str, str], None],
    ) -> dict[str, Any]:
        if sm.state != SessionState.REVIEW_PENDING or self._pending is None:
            raise InvalidStateError(f"No pending review episode in state {sm.state.value}")
        pending = self._pending
        self._pending = None
        pending.report.forced_override = True
        pending.report.override_reason = reason.strip() or "operator_manual_override"
        receipt = _commit_staged_plan(sink, pending.job, pending.payload, pending.wal_base)
        cov = self._qc.commit_override_coverage(pending.sample)
        self._last_report = pending.report.to_dict()
        append_qc_ledger(self._ledger_path, pending.report)
        sm.transition(SessionState.ARMED, reason="qc_override_committed")
        msg = f"Override ep#{pending.report.episode_index}: {pending.report.override_reason}"
        log_incident("qc_red_override", msg)
        return {
            "ok": True, "approved_override": True, "state": sm.state.value,
            "receipt": {**receipt, **pending.drop_summary},
            "qc_report": pending.report.to_dict(), "coverage": cov.to_dict(),
        }
