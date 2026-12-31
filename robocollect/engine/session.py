"""Lean EdgeSessionController orchestrating adapter, sink, preflight, QC gate, and IPC."""

from __future__ import annotations

import threading
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..adapters.protocol import AdapterInfo, CapturedStep, HardwareAdapter
from ..faults.builtin import ChaosConfig, build_default_fault_pipeline
from ..preflight import PreflightReport
from ..qc.types import QCThresholds
from ..sinks.protocol import DatasetSink, SinkJobConfig
from ..sinks.registry import create_sink
from ..sync import EpisodeSyncAudit
from .config import SessionConfig
from .paths import SessionPaths
from .preview import advance_idle_preview, encode_preview_jpegs
from .review_gate import ReviewGateManager
from .snapshot import build_session_snapshot
from .state_machine import InvalidStateError, SessionState, SessionStateMachine
from .stop_flow import (
    execute_session_preflight,
    launch_capture_thread,
    run_discard_last,
    run_explicit_recovery,
    run_startup_recovery,
    settle_finished_episode,
    spawn_writer_for_session,
)
from .telemetry import TelemetryHub
from .writer_ipc import IsolatedWriterHandle


class EdgeSessionController:
    """Thread-safe coordinator owning one edge recording session lifecycle."""

    def __init__(
        self, *, output_dir: Path, adapter_id: str = "synthetic", sink_id: str = "lerobot_v21",
        fps: int = 30, width: int = 640, height: int = 480,
        task_prompt: str = "pick_and_place_demo", queue_capacity: int = 64,
        adapter_options: dict[str, Any] | None = None,
        drop_fill_max_ratio: float = 0.01, drop_fill_max_gap: int = 2,
        qc_gate_enabled: bool = True,
    ) -> None:
        self._lock = threading.RLock()
        paths = SessionPaths.from_raw(output_dir)
        paths.ensure_root()
        self._cfg = SessionConfig(
            paths=paths, fps=int(fps), width=int(width), height=int(height),
            task_prompt=task_prompt, queue_capacity=max(4, int(queue_capacity)),
            adapter_options=dict(adapter_options or {}),
            drop_fill_max_ratio=float(drop_fill_max_ratio), drop_fill_max_gap=drop_fill_max_gap,
        )
        self._sink: DatasetSink = create_sink(sink_id)
        self._adapter: HardwareAdapter = self._cfg.create_adapter(adapter_id)
        self._sm, self._chaos = SessionStateMachine(), ChaosConfig()
        self._faults, self._c1_hook = build_default_fault_pipeline(self._chaos)
        self._telemetry = TelemetryHub(
            target_fps=self._adapter.info().fps, queue_capacity=self._cfg.queue_capacity
        )
        self._writer: IsolatedWriterHandle | None = None
        self._active_job: SinkJobConfig | None = None
        self._capture_thread: threading.Thread | None = None
        self._stop_event, self._sync_audit = threading.Event(), EpisodeSyncAudit()
        self._active_run_id: str | None = None
        self._active_episode_index: int | None = None
        self._latest_step: CapturedStep | None = None
        self._incidents: deque[dict[str, Any]] = deque(maxlen=60)
        self._last_receipt: dict[str, Any] | None = None
        qc_th = QCThresholds(
            max_drop_ratio=float(drop_fill_max_ratio), max_drop_gap=drop_fill_max_gap
        )
        self._review = ReviewGateManager(paths.root, enabled=qc_gate_enabled, thresholds=qc_th)
        self._preview_tick = 0
        run_startup_recovery(
            dataset_root=paths.root, sink=self._sink, sm=self._sm, log_incident=self._log_incident
        )

    def _log_incident(self, kind: str, message: str) -> None:
        ts = datetime.now(timezone.utc).isoformat()
        self._incidents.append({"ts_iso": ts, "kind": kind, "message": message})

    @property
    def state(self) -> SessionState: return self._sm.state
    @property
    def output_dir(self) -> Path: return self._cfg.paths.root
    @property
    def adapter_info(self) -> AdapterInfo: return self._adapter.info()
    @property
    def review_gate(self) -> ReviewGateManager: return self._review

    def _join_capture_thread(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        if self._capture_thread is not None and self._capture_thread.is_alive():
            self._capture_thread.join(timeout=timeout)
        self._capture_thread = None

    def configure(
        self, *, adapter_id: str | None = None, sink_id: str | None = None,
        fps: int | None = None, task_prompt: str | None = None,
        output_dir: Path | None = None, env_id: str | None = None,
        strict_calib_sync: bool | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if self._sm.state not in (SessionState.IDLE, SessionState.ARMED):
                raise InvalidStateError(f"Cannot reconfigure in state {self._sm.state.value}")
            old_adapter = self._adapter
            self._adapter, self._sink, hw_changed = self._cfg.apply_patch(
                current_adapter=self._adapter, current_sink=self._sink,
                adapter_id=adapter_id, sink_id=sink_id, fps=fps, task_prompt=task_prompt,
                output_dir=output_dir, env_id=env_id, strict_calib_sync=strict_calib_sync,
            )
            if self._adapter is not old_adapter:
                self._latest_step = None
                self._telemetry.reset(target_fps=self._adapter.info().fps)
            if output_dir is not None:
                self._review.rebind_root(self._cfg.paths.root)
            if hw_changed:
                self._sm.invalidate_preflight(reason="hardware_or_io_config_changed")
            return self.snapshot()

    def update_chaos(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._chaos.update(patch)
            if self._writer is not None and "c2_slow_disk_ms" in patch:
                self._writer.set_slow_disk_delay(self._chaos.c2_slow_disk_ms)
            if "c1_camera_drop_s" in patch and self._sm.state == SessionState.RECORDING:
                self._c1_hook.trigger_live()
            if "c4_preflight_disk_low" in patch or "c4_preflight_encoder_fail" in patch:
                self._sm.invalidate_preflight(reason="chaos_preflight_flag_changed")
            return self._chaos.to_dict()

    def trigger_writer_kill_now(self) -> dict[str, Any]:
        with self._lock:
            if self._writer is None or not self._writer.is_alive():
                raise InvalidStateError("No active writer subprocess to kill")
            pid = self._writer.pid
            self._writer.kill_hard()
            self._log_incident("chaos_c3", f"Injected SIGKILL on writer pid={pid}")
            return {"killed": True, "pid": pid}

    def _kill_writer_locked(self) -> None:
        if self._writer is not None:
            self._writer.kill_hard()
            self._writer = None

    def run_preflight(self) -> PreflightReport:
        with self._lock:
            report, step = execute_session_preflight(
                adapter=self._adapter, dataset_root=self._cfg.paths.root,
                sink_id=self._sink.sink_id, strict_calib_sync=self._cfg.strict_calib_sync,
                faults=self._faults, sm=self._sm, log_incident=self._log_incident,
            )
            if step is not None:
                self._latest_step = step
            return report

    def _set_latest_step(self, step: CapturedStep) -> None:
        self._latest_step = step

    def start_recording(
        self, *, task_prompt: str | None = None,
        prewarmed_writer: IsolatedWriterHandle | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if task_prompt is not None and task_prompt.strip():
                self._cfg.task_prompt = task_prompt.strip()
            self._sm.assert_can_start_recording(
                self._cfg.fingerprint(adapter=self._adapter, sink=self._sink)
            )
            if prewarmed_writer is not None and prewarmed_writer.is_alive():
                writer, run_id = prewarmed_writer, prewarmed_writer.job.run_id
            else:
                run_id, writer = spawn_writer_for_session(
                    cfg=self._cfg, adapter=self._adapter, sink=self._sink,
                    chaos=self._chaos, defer_commit=self._review.enabled,
                )
            job = writer.job
            self._writer, self._active_run_id, self._active_job = writer, run_id, job
            self._active_episode_index = job.allocation.episode_index
            self._stop_event.clear()
            self._faults.reset_for_run()
            self._sync_audit.reset(sync_mode=str(self._adapter.get_sync_status()["sync_mode"]))
            self._telemetry.reset(target_fps=self._adapter.info().fps, writer_pid=writer.pid)
            self._sm.transition(SessionState.RECORDING, reason="recording_started")
            self._capture_thread = launch_capture_thread(
                run_id=run_id, adapter=self._adapter, writer=writer, faults=self._faults,
                sm=self._sm, telemetry=self._telemetry, stop_event=self._stop_event,
                on_step=self._set_latest_step, log_incident=self._log_incident,
                sync_audit=self._sync_audit,
            )
            return {
                "run_id": run_id, "episode_index": job.allocation.episode_index,
                "writer_pid": writer.pid, "state": self._sm.state.value,
            }

    def stop_recording(self) -> dict[str, Any]:
        self._join_capture_thread(timeout=5.0)
        with self._lock:
            writer, run_id, job = self._writer, self._active_run_id, self._active_job
            if self._sm.state == SessionState.QUARANTINED:
                return {"ok": False, "state": "QUARANTINED", "error": "Writer crashed; recover."}
            if self._sm.state not in (SessionState.RECORDING, SessionState.DEGRADED):
                raise InvalidStateError(f"Not recording (state={self._sm.state.value})")
            self._sm.transition(SessionState.FINALIZING, reason="stop_requested")
            ep_idx = int(self._active_episode_index or 0)
            sidecars = {
                "calibration": self._adapter.get_calibration(),
                "sync_audit": self._sync_audit.summary(episode_index=ep_idx),
            }
        assert writer is not None
        result = (
            writer.finish_to_staging(timeout_s=30.0, sidecars=sidecars)
            if self._review.enabled
            else writer.finish(timeout_s=30.0, sidecars=sidecars)
        )
        with self._lock:
            self._writer = self._active_run_id = self._active_episode_index = None
            self._active_job = None
            settled = settle_finished_episode(
                result, job=job, run_id=run_id, sink=self._sink, sm=self._sm,
                dataset_root=self._cfg.paths.root, chaos=self._chaos,
                review=self._review, log_incident=self._log_incident, writer=writer,
            )
            if settled.get("ok"):
                self._last_receipt = settled.get("receipt") or {}
            return settled

    def send_control_input(self, command: dict[str, Any]) -> None:
        with self._lock:
            self._adapter.set_control_input(command)

    def discard_pending_review(self) -> dict[str, Any]:
        with self._lock:
            return self._review.discard_pending(sm=self._sm, log_incident=self._log_incident)

    def approve_pending_review(self, *, reason: str = "operator_manual_override") -> dict[str, Any]:
        with self._lock:
            res = self._review.approve_pending(
                sink=self._sink, sm=self._sm, reason=reason, log_incident=self._log_incident
            )
            self._last_receipt = res.get("receipt") or {}
            return res

    def recover_quarantine(self) -> dict[str, Any]:
        self._join_capture_thread(timeout=3.0)
        with self._lock:
            self._kill_writer_locked()
            self._review.clear_pending()
            return run_explicit_recovery(
                dataset_root=self._cfg.paths.root, sink=self._sink, sm=self._sm,
                chaos=self._chaos, log_incident=self._log_incident,
            )

    def discard_last(self) -> dict[str, Any]:
        with self._lock:
            return run_discard_last(
                dataset_root=self._cfg.paths.root, sink=self._sink,
                sm=self._sm, log_incident=self._log_incident,
            )

    def prewarm_next_writer(self) -> IsolatedWriterHandle:
        with self._lock:
            return spawn_writer_for_session(
                cfg=self._cfg, adapter=self._adapter, sink=self._sink,
                chaos=self._chaos, defer_commit=self._review.enabled,
            )[1]

    def latest_preview_jpegs(self, *, max_width: int = 480, quality: int = 76) -> dict[str, bytes]:
        step, idle = self._latest_step, (SessionState.IDLE, SessionState.ARMED)
        if step is None or self._sm.state in idle:
            with self._lock:
                if self._adapter.info().available and self._sm.state in idle:
                    self._preview_tick, step = advance_idle_preview(
                        self._adapter, self._preview_tick, self._cfg.fps
                    )
                    self._latest_step = step
        return encode_preview_jpegs(step, max_width=max_width, quality=quality)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return build_session_snapshot(
                cfg=self._cfg, adapter=self._adapter, sink=self._sink, sm=self._sm,
                chaos=self._chaos, telemetry=self._telemetry, latest_step=self._latest_step,
                active_run_id=self._active_run_id, active_episode_index=self._active_episode_index,
                incidents=list(self._incidents), last_receipt=self._last_receipt,
                review_gate=self._review,
            )

    def shutdown(self) -> None:
        self._join_capture_thread(timeout=3.0)
        with self._lock:
            self._kill_writer_locked()
            self._adapter.close()
