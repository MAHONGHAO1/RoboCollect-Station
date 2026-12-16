"""Lean EdgeSessionController orchestrating adapter, sink, preflight, faults, and writer IPC."""

from __future__ import annotations

import threading
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..adapters.protocol import AdapterInfo, CapturedStep, HardwareAdapter
from ..faults.builtin import ChaosConfig, build_default_fault_pipeline
from ..preflight import PreflightReport, run_preflight
from ..sinks.protocol import DatasetSink
from ..sinks.registry import create_sink
from ..sync import EpisodeSyncAudit
from .config import SessionConfig
from .file_lock import dataset_lock
from .pacer import run_capture_loop
from .paths import SessionPaths
from .preview import encode_preview_jpegs
from .recovery import list_pending_staging, recover_orphan_staging
from .sidecars import persist_episode_sidecars
from .snapshot import build_session_snapshot
from .state_machine import InvalidStateError, SessionState, SessionStateMachine
from .stop_flow import settle_stop_result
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
        self._sm = SessionStateMachine()
        self._chaos = ChaosConfig()
        self._faults, self._c1_hook = build_default_fault_pipeline(self._chaos)
        self._telemetry = TelemetryHub(
            target_fps=self._adapter.info().fps, queue_capacity=self._cfg.queue_capacity
        )
        self._writer: IsolatedWriterHandle | None = None
        self._capture_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._active_run_id: str | None = None
        self._active_episode_index: int | None = None
        self._latest_step: CapturedStep | None = None
        self._incidents: deque[dict[str, Any]] = deque(maxlen=60)
        self._last_receipt: dict[str, Any] | None = None
        self._sync_audit = EpisodeSyncAudit()
        self._preview_tick = 0
        self._recover_on_startup()

    def _recover_on_startup(self) -> None:
        if list_pending_staging(self._cfg.paths.root):
            self._sm.transition(SessionState.RECOVERING, reason="startup_orphan_detected")
            rec = recover_orphan_staging(self._cfg.paths.root, reason="startup_recovery")
            self._log_incident("recovery", f"Quarantined {rec['recovered_count']} orphan run(s)")
            self._sm.transition(SessionState.IDLE, reason="startup_recovery_complete")

    def _log_incident(self, kind: str, message: str) -> None:
        self._incidents.append(
            {"ts_iso": datetime.now(timezone.utc).isoformat(), "kind": kind, "message": message}
        )

    @property
    def state(self) -> SessionState:
        return self._sm.state

    @property
    def output_dir(self) -> Path:
        return self._cfg.paths.root

    @property
    def adapter_info(self) -> AdapterInfo:
        return self._adapter.info()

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

    def send_control_input(self, command: dict[str, Any]) -> None:
        with self._lock:
            self._adapter.set_control_input(command)

    def run_preflight(self) -> PreflightReport:
        with self._lock:
            if self._sm.state not in (SessionState.IDLE, SessionState.ARMED):
                raise InvalidStateError(f"Cannot run preflight in state {self._sm.state.value}")
            self._sm.transition(SessionState.PREFLIGHT, reason="preflight_requested")
            overrides = self._faults.preflight_overrides()
            report = run_preflight(
                self._adapter, output_dir=self._cfg.paths.root, sink_id=self._sink.sink_id,
                inject_disk_low=overrides.get("inject_disk_low", False),
                inject_encoder_fail=overrides.get("inject_encoder_fail", False),
                strict_calib_sync=self._cfg.strict_calib_sync,
            )
            self._sm.record_preflight_result(report)
            if report.passed:
                self._latest_step = self._adapter.read_step(0, 0.0)
            else:
                failed = ", ".join(report.to_dict()["failed_ids"])
                self._log_incident("preflight_blocked", f"Preflight blocked: {failed}")
            return report

    def start_recording(self, *, task_prompt: str | None = None) -> dict[str, Any]:
        with self._lock:
            if task_prompt is not None and task_prompt.strip():
                self._cfg.task_prompt = task_prompt.strip()
            self._sm.assert_can_start_recording(
                self._cfg.fingerprint(adapter=self._adapter, sink=self._sink)
            )
            run_id, job = self._cfg.build_sink_job(adapter=self._adapter, sink=self._sink)
            writer = IsolatedWriterHandle(
                job,
                initial_delay_ms=self._chaos.c2_slow_disk_ms,
                queue_capacity=self._cfg.queue_capacity,
                drop_policy=self._cfg.drop_policy(),
            )
            pid = writer.start()
            self._writer, self._active_run_id = writer, run_id
            self._active_episode_index = job.allocation.episode_index
            self._stop_event.clear()
            self._faults.reset_for_run()
            self._sync_audit.reset(sync_mode=str(self._adapter.get_sync_status()["sync_mode"]))
            self._telemetry.reset(target_fps=self._adapter.info().fps, writer_pid=pid)
            self._sm.transition(SessionState.RECORDING, reason="recording_started")
            self._spawn_capture_thread(run_id, writer)
            return {
                "run_id": run_id, "episode_index": job.allocation.episode_index,
                "writer_pid": pid, "state": self._sm.state.value,
            }

    def _kill_active_writer(self) -> None:
        if self._writer is not None:
            self._writer.kill_hard()
            self._writer = None

    def _spawn_capture_thread(self, run_id: str, writer: IsolatedWriterHandle) -> None:
        kwargs = {
            "fps": self._adapter.info().fps, "adapter": self._adapter, "writer": writer,
            "faults": self._faults, "sm": self._sm, "telemetry": self._telemetry,
            "stop_event": self._stop_event, "on_step": self._set_latest_step,
            "log_incident": self._log_incident, "sync_audit": self._sync_audit,
        }
        self._capture_thread = threading.Thread(
            target=run_capture_loop, kwargs=kwargs, name=f"rc-{run_id}", daemon=True
        )
        self._capture_thread.start()

    def _set_latest_step(self, step: CapturedStep) -> None:
        self._latest_step = step

    def stop_recording(self) -> dict[str, Any]:
        self._join_capture_thread(timeout=5.0)
        with self._lock:
            writer, run_id = self._writer, self._active_run_id
            if self._sm.state == SessionState.QUARANTINED:
                return {"ok": False, "state": "QUARANTINED", "error": "Writer crashed; recover."}
            if self._sm.state not in (SessionState.RECORDING, SessionState.DEGRADED):
                raise InvalidStateError(f"Not recording (state={self._sm.state.value})")
            self._sm.transition(SessionState.FINALIZING, reason="stop_requested")
        assert writer is not None
        result = writer.finish(timeout_s=30.0)
        with self._lock:
            self._writer = self._active_run_id = self._active_episode_index = None
            if result.get("ok"):
                receipt = result.get("receipt") or {}
                self._last_receipt = receipt
                ep_i = int(receipt.get("episode_index", 0))
                audit = self._sync_audit.summary(episode_index=ep_i)
                audit["filled_frames"] = list(receipt.get("filled_frames", []))
                audit["dropped_frames"] = int(receipt.get("dropped_frames", 0))
                persist_episode_sidecars(
                    self._cfg.paths.root, episode_index=ep_i,
                    calibration=self._adapter.get_calibration(), sync_audit=audit,
                )
            return settle_stop_result(
                result, sm=self._sm, dataset_root=self._cfg.paths.root, run_id=run_id,
                log_incident=self._log_incident,
            )

    def recover_quarantine(self) -> dict[str, Any]:
        self._join_capture_thread(timeout=3.0)
        with self._lock:
            self._kill_active_writer()
            if self._sm.state in (SessionState.QUARANTINED, SessionState.IDLE):
                self._sm.transition(SessionState.RECOVERING, reason="recovery_requested")
            rec = recover_orphan_staging(self._cfg.paths.root, reason="explicit_recovery")
            self._chaos.c3_kill_writer_after_frames = 0
            if self._sm.state == SessionState.RECOVERING:
                self._sm.transition(SessionState.IDLE, reason="recovery_complete")
            self._sm.invalidate_preflight(reason="post_recovery_recheck_required")
            self._log_incident("recovery", f"Recovered {rec['recovered_count']} orphan run(s)")
            return rec

    def discard_last(self) -> dict[str, Any]:
        with self._lock:
            if self._sm.state not in (SessionState.IDLE, SessionState.ARMED):
                raise InvalidStateError(f"Cannot discard in state {self._sm.state.value}")
            with dataset_lock(self._cfg.paths.root):
                res = self._sink.discard_last(self._cfg.paths.root)
            if res.get("discarded"):
                self._log_incident("discard", f"Discarded episode #{res['episode_index']}")
            return res

    def latest_preview_jpegs(self, *, max_width: int = 480, quality: int = 76) -> dict[str, bytes]:
        step = self._latest_step
        should_advance = step is None or self._sm.state in (SessionState.IDLE, SessionState.ARMED)
        if should_advance:
            with self._lock:
                if self._adapter.info().available and self._sm.state in (
                    SessionState.IDLE,
                    SessionState.ARMED,
                ):
                    self._preview_tick += 1
                    step = self._adapter.read_step(
                        self._preview_tick, self._preview_tick / float(max(1, self._cfg.fps))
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
            )

    def shutdown(self) -> None:
        self._join_capture_thread(timeout=3.0)
        with self._lock:
            self._kill_active_writer()
            self._adapter.close()
