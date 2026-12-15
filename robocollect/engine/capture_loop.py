"""EdgeSessionController: non-blocking capture loop, telemetry ring, chaos hooks, and IPC orchestration."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import io
import os
from pathlib import Path
import threading
import time
from typing import Any
import uuid

from PIL import Image
import psutil

from ..adapters.protocol import AdapterInfo, CapturedStep, HardwareAdapter
from ..adapters.registry import create_adapter, list_adapters
from ..chaos import ChaosConfig
from ..preflight import PreflightReport, compute_config_fingerprint, run_preflight
from ..version import APP_VERSION
from .file_lock import dataset_lock
from .lerobot_v21 import (
    discard_last_episode,
    list_committed_episodes,
    next_episode_allocation,
)
from .recovery import (
    STAGING_DIR_NAME,
    list_pending_staging,
    list_quarantined_runs,
    recover_orphan_staging,
)
from .state_machine import InvalidStateError, SessionState, SessionStateMachine
from .writer_worker import IsolatedWriterHandle, WriterJobConfig


class EdgeSessionController:
    """Thread-safe controller owning one edge recording session lifecycle."""

    def __init__(
        self,
        *,
        output_dir: Path,
        adapter_id: str = "synthetic",
        fps: int = 30,
        width: int = 640,
        height: int = 480,
        task_prompt: str = "pick_and_place_demo",
        queue_capacity: int = 64,
    ) -> None:
        self._lock = threading.RLock()
        self._output_dir = Path(output_dir).expanduser().resolve()
        self._output_dir.mkdir(parents=True, exist_ok=True)
        self._fps = int(fps)
        self._width = int(width)
        self._height = int(height)
        self._task_prompt = task_prompt
        self._queue_capacity = max(4, int(queue_capacity))
        self._adapter: HardwareAdapter = create_adapter(
            adapter_id, fps=self._fps, width=self._width, height=self._height
        )
        self._adapter.open()
        self._sm = SessionStateMachine()
        self._chaos = ChaosConfig()
        self._proc = psutil.Process(os.getpid())
        self._proc.cpu_percent(interval=None)

        self._writer: IsolatedWriterHandle | None = None
        self._capture_thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._active_run_id: str | None = None
        self._active_episode_index: int | None = None

        self._telemetry_ring: deque[dict[str, Any]] = deque(maxlen=240)
        self._latest_step: CapturedStep | None = None
        self._latest_telemetry: dict[str, Any] = self._empty_telemetry()
        self._incidents: deque[dict[str, Any]] = deque(maxlen=60)
        self._last_receipt: dict[str, Any] | None = None
        self._c1_drop_until: float = 0.0
        self._c1_armed_for_run: bool = False
        self._c5_injected_for_run: bool = False
        self._live_preview_step: int = 0

        # Recover any orphan staging left from a prior hard crash on startup
        if list_pending_staging(self._output_dir):
            self._sm.transition(SessionState.RECOVERING, reason="startup_orphan_detected")
            rec = recover_orphan_staging(self._output_dir, reason="startup_recovery")
            self._log_incident("recovery", f"Quarantined {rec['recovered_count']} orphan staging run(s)")
            self._sm.transition(SessionState.IDLE, reason="startup_recovery_complete")

    def _empty_telemetry(self) -> dict[str, Any]:
        return {
            "ts_s": 0.0,
            "actual_fps": 0.0,
            "target_fps": self._fps,
            "step_latency_ms": 0.0,
            "parent_rss_mb": round(self._proc.memory_info().rss / (1024 * 1024), 2),
            "parent_cpu_pct": 0.0,
            "writer_rss_mb": 0.0,
            "writer_cpu_pct": 0.0,
            "writer_pid": 0,
            "queue_depth": 0,
            "max_queue_depth": 0,
            "queue_capacity": self._queue_capacity,
            "frames_captured": 0,
            "frames_written": 0,
            "frames_dropped": 0,
        }

    def _log_incident(self, kind: str, message: str) -> None:
        self._incidents.append(
            {
                "ts_iso": datetime.now(timezone.utc).isoformat(),
                "kind": kind,
                "message": message,
            }
        )

    @property
    def state(self) -> SessionState:
        return self._sm.state

    @property
    def output_dir(self) -> Path:
        return self._output_dir

    @property
    def adapter_info(self) -> AdapterInfo:
        return self._adapter.info()

    def _current_fingerprint(self) -> str:
        info = self._adapter.info()
        return compute_config_fingerprint(
            adapter_id=info.adapter_id,
            fps=info.fps,
            output_dir=self._output_dir,
            camera_keys=tuple(c.key for c in info.cameras),
        )

    def configure(
        self,
        *,
        adapter_id: str | None = None,
        fps: int | None = None,
        task_prompt: str | None = None,
        output_dir: Path | None = None,
    ) -> dict[str, Any]:
        """Update session parameters while IDLE/ARMED; invalidates stale preflight."""
        with self._lock:
            if self._sm.state not in (SessionState.IDLE, SessionState.ARMED):
                raise InvalidStateError(f"Cannot reconfigure while in state {self._sm.state.value}")
            need_recreate = False
            next_adapter_id = adapter_id or self._adapter.info().adapter_id
            if adapter_id is not None and adapter_id != self._adapter.info().adapter_id:
                need_recreate = True
            if fps is not None and int(fps) != self._fps:
                self._fps = max(5, min(60, int(fps)))
                need_recreate = True
            if task_prompt is not None:
                self._task_prompt = task_prompt.strip() or "default_task"
            if output_dir is not None:
                self._output_dir = Path(output_dir).expanduser().resolve()
                self._output_dir.mkdir(parents=True, exist_ok=True)
            if need_recreate:
                self._adapter.close()
                self._adapter = create_adapter(
                    next_adapter_id,
                    fps=self._fps,
                    width=self._width,
                    height=self._height,
                )
                if self._adapter.info().available:
                    self._adapter.open()
                self._latest_step = None
            if need_recreate or output_dir is not None:
                self._sm.invalidate_preflight(reason="hardware_or_io_config_changed")
            return self.snapshot()

    def update_chaos(self, patch: dict[str, Any]) -> dict[str, Any]:
        """Hot-update chaos fault injection switches (live propagation to running writer)."""
        with self._lock:
            self._chaos.update(patch)
            if self._writer is not None and "c2_slow_disk_ms" in patch:
                self._writer.set_slow_disk_delay(self._chaos.c2_slow_disk_ms)
            if "c1_camera_drop_s" in patch and self._chaos.c1_camera_drop_s > 0.0:
                if self._sm.state == SessionState.RECORDING:
                    self._c1_drop_until = time.monotonic() + self._chaos.c1_camera_drop_s
                    self._c1_armed_for_run = False
            if (
                "c4_preflight_disk_low" in patch
                or "c4_preflight_encoder_fail" in patch
            ):
                self._sm.invalidate_preflight(reason="chaos_preflight_flag_changed")
            return self._chaos.to_dict()

    def trigger_writer_kill_now(self) -> dict[str, Any]:
        """Immediately kill the active writer subprocess (live C3 chaos trigger)."""
        with self._lock:
            if self._writer is None or not self._writer.is_alive():
                raise InvalidStateError("No active writer subprocess to kill")
            pid = self._writer.pid
            self._writer.kill_hard()
            self._log_incident("chaos_c3", f"Injected SIGKILL on writer subprocess pid={pid}")
            return {"killed": True, "pid": pid}

    def send_control_input(self, command: dict[str, float]) -> None:
        with self._lock:
            self._adapter.set_control_input(command)

    def run_preflight(self) -> PreflightReport:
        """Execute 6-point preflight gate and update FSM to ARMED or IDLE."""
        with self._lock:
            if self._sm.state not in (SessionState.IDLE, SessionState.ARMED):
                raise InvalidStateError(f"Cannot run preflight in state {self._sm.state.value}")
            self._sm.transition(SessionState.PREFLIGHT, reason="preflight_requested")
            report = run_preflight(
                self._adapter,
                output_dir=self._output_dir,
                inject_disk_low=self._chaos.c4_preflight_disk_low,
                inject_encoder_fail=self._chaos.c4_preflight_encoder_fail,
            )
            self._sm.record_preflight_result(report)
            if report.passed:
                self._latest_step = self._adapter.read_step(0, 0.0)
            else:
                failed = ", ".join(report.to_dict()["failed_ids"])
                self._log_incident("preflight_blocked", f"Preflight blocked: {failed}")
            return report

    def start_recording(self, *, task_prompt: str | None = None) -> dict[str, Any]:
        """Launch isolated writer subprocess and start non-blocking capture loop."""
        with self._lock:
            if task_prompt is not None and task_prompt.strip():
                self._task_prompt = task_prompt.strip()
            self._sm.assert_can_start_recording(self._current_fingerprint())

            alloc = next_episode_allocation(self._output_dir, self._task_prompt)
            run_id = f"run_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}_{uuid.uuid4().hex[:6]}"
            staging_dir = self._output_dir / STAGING_DIR_NAME / run_id
            job = WriterJobConfig(
                run_id=run_id,
                dataset_root=str(self._output_dir),
                staging_dir=str(staging_dir),
                adapter_info=self._adapter.info(),
                episode_index=alloc["episode_index"],
                global_index_start=alloc["global_index_start"],
                task_index=alloc["task_index"],
                task_prompt=self._task_prompt,
                slow_disk_delay_ms=self._chaos.c2_slow_disk_ms,
            )
            writer = IsolatedWriterHandle(job, queue_capacity=self._queue_capacity)
            writer_pid = writer.start()

            self._writer = writer
            self._active_run_id = run_id
            self._active_episode_index = alloc["episode_index"]
            self._stop_event.clear()
            self._telemetry_ring.clear()
            self._latest_telemetry = self._empty_telemetry()
            self._latest_telemetry["writer_pid"] = writer_pid
            self._c1_drop_until = 0.0
            self._c1_armed_for_run = self._chaos.c1_camera_drop_s > 0.0
            self._c5_injected_for_run = False

            self._sm.transition(
                SessionState.RECORDING,
                reason="recording_started",
                detail={"run_id": run_id, "episode_index": alloc["episode_index"], "writer_pid": writer_pid},
            )
            thread = threading.Thread(
                target=self._capture_loop_main,
                args=(writer,),
                name=f"robocollect-capture-{run_id}",
                daemon=True,
            )
            self._capture_thread = thread
            thread.start()
            return {
                "run_id": run_id,
                "episode_index": alloc["episode_index"],
                "writer_pid": writer_pid,
                "state": self._sm.state.value,
            }

    def _handle_chaos_c1(self, step: CapturedStep, step_idx: int) -> bool:
        now = time.monotonic()
        if self._c1_armed_for_run and step_idx >= 5:
            self._c1_armed_for_run = False
            self._c1_drop_until = now + self._chaos.c1_camera_drop_s
            self._log_incident("chaos_c1", f"Injected camera dropout ({self._chaos.c1_camera_drop_s:.1f}s)")
        if self._c1_drop_until > now:
            if step.camera_status:
                last_cam = list(step.camera_status.keys())[-1]
                step.camera_status[last_cam] = "disconnected"
            if self._sm.state == SessionState.RECORDING:
                self._sm.transition(SessionState.DEGRADED, reason="camera_dropout")
            return True
        return False

    def _apply_chaos_c5(self, step: CapturedStep, step_idx: int) -> None:
        if self._chaos.c5_timestamp_spike and not self._c5_injected_for_run and step_idx == 10:
            self._c5_injected_for_run = True
            step.timestamp_s = round(step.timestamp_s + 0.45, 6)
            step.state = step.state.copy()
            step.state[0] = float(step.state[0] + 15.0)
            step.state[1] = float(step.state[1] - 15.0)
            self._log_incident(
                "chaos_c5",
                "Injected intentional +0.45s timestamp jump & joint spike for RoboData QC demo",
            )

    def _update_degraded_status(self, *, cam_dropped: bool, queue_ratio: float) -> None:
        if cam_dropped or queue_ratio >= 0.5:
            if self._sm.state == SessionState.RECORDING:
                reason = "camera_dropout" if cam_dropped else "queue_backpressure"
                self._sm.transition(SessionState.DEGRADED, reason=reason)
                if reason == "queue_backpressure":
                    self._log_incident("chaos_c2", f"Queue high watermark ({int(queue_ratio * 100)}%)")
        elif self._sm.state == SessionState.DEGRADED and queue_ratio <= 0.25:
            self._sm.transition(SessionState.RECORDING, reason="degradation_cleared")

    def _record_telemetry(
        self,
        *,
        writer: IsolatedWriterHandle,
        elapsed_s: float,
        step_latency_ms: float,
        actual_fps: float,
        frames_captured: int,
    ) -> None:
        q_depth = writer.queue_depth()
        point = {
            "ts_s": round(elapsed_s, 3),
            "actual_fps": round(actual_fps, 2),
            "target_fps": self._fps,
            "step_latency_ms": round(step_latency_ms, 2),
            "parent_rss_mb": round(self._proc.memory_info().rss / (1024 * 1024), 2),
            "parent_cpu_pct": round(self._proc.cpu_percent(interval=None), 1),
            "writer_rss_mb": round(writer.last_rss_mb, 2),
            "writer_cpu_pct": round(writer.last_cpu_pct, 1),
            "writer_pid": writer.pid,
            "queue_depth": q_depth,
            "max_queue_depth": writer.max_queue_depth,
            "queue_capacity": writer.queue_capacity,
            "frames_captured": frames_captured,
            "frames_written": writer.frames_written,
            "frames_dropped": writer.frames_dropped,
        }
        self._latest_telemetry = point
        self._telemetry_ring.append(point)

    def _capture_loop_main(self, writer: IsolatedWriterHandle) -> None:
        dt = 1.0 / float(self._fps)
        t_start = time.perf_counter()
        prev_tick = t_start
        step_idx = 0
        ts_offset_s = 0.0

        while not self._stop_event.is_set():
            tick_start = time.perf_counter()
            writer.poll_status()

            if not writer.is_alive():
                if self._sm.state in (SessionState.RECORDING, SessionState.DEGRADED):
                    self._sm.transition(
                        SessionState.QUARANTINED,
                        reason="writer_subprocess_died",
                        detail={"pid": writer.pid, "frames_written": writer.frames_written},
                    )
                    self._log_incident(
                        "writer_crash",
                        f"Writer subprocess pid={writer.pid} exited unexpectedly; staging quarantined.",
                    )
                break

            if (
                self._chaos.c3_kill_writer_after_frames > 0
                and step_idx >= self._chaos.c3_kill_writer_after_frames
            ):
                writer.kill_hard()
                self._log_incident(
                    "chaos_c3",
                    f"Auto-triggered C3 SIGKILL after {step_idx} frames (pid={writer.pid})",
                )
                continue

            nominal_ts = round(step_idx * dt + ts_offset_s, 6)
            step = self._adapter.read_step(step_idx, nominal_ts)
            cam_dropped = self._handle_chaos_c1(step, step_idx)
            self._apply_chaos_c5(step, step_idx)
            if self._c5_injected_for_run and step_idx == 10:
                ts_offset_s = 0.45

            self._latest_step = step
            writer.submit_frame(step.timestamp_s, step.state, step.action, step.images)
            step_idx += 1

            step_latency_ms = (time.perf_counter() - tick_start) * 1000.0
            actual_fps = 1.0 / max(1e-4, tick_start - prev_tick) if step_idx > 1 else float(self._fps)
            prev_tick = tick_start
            q_ratio = writer.queue_depth() / float(writer.queue_capacity)
            self._update_degraded_status(cam_dropped=cam_dropped, queue_ratio=q_ratio)
            self._record_telemetry(
                writer=writer,
                elapsed_s=tick_start - t_start,
                step_latency_ms=step_latency_ms,
                actual_fps=min(actual_fps, self._fps * 1.5),
                frames_captured=step_idx,
            )

            next_deadline = t_start + step_idx * dt
            sleep_s = next_deadline - time.perf_counter()
            if sleep_s > 0.0:
                self._stop_event.wait(timeout=sleep_s)

    def stop_recording(self) -> dict[str, Any]:
        """Stop capture loop, drain writer subprocess, and finalize LeRobot v2.1 commit."""
        self._stop_event.set()
        thread = self._capture_thread
        if thread is not None and thread.is_alive():
            thread.join(timeout=5.0)
        self._capture_thread = None

        with self._lock:
            writer = self._writer
            if self._sm.state == SessionState.QUARANTINED:
                return {
                    "ok": False,
                    "state": SessionState.QUARANTINED.value,
                    "error": "Writer crashed during recording; run recover_quarantine().",
                }
            if self._sm.state not in (SessionState.RECORDING, SessionState.DEGRADED):
                raise InvalidStateError(f"Not currently recording (state={self._sm.state.value})")
            self._sm.transition(SessionState.FINALIZING, reason="stop_requested")

        assert writer is not None
        result = writer.finish(timeout_s=30.0)
        with self._lock:
            self._writer = None
            self._active_run_id = None
            self._active_episode_index = None
            if result.get("ok"):
                self._last_receipt = result.get("receipt")
                self._sm.transition(
                    SessionState.ARMED,
                    reason="episode_committed",
                    detail={"episode_index": (self._last_receipt or {}).get("episode_index")},
                )
            else:
                self._sm.transition(
                    SessionState.QUARANTINED,
                    reason="finalize_failed",
                    detail={"error": result.get("error", "unknown")},
                )
                self._log_incident("finalize_failed", str(result.get("error", "unknown")))
            return result

    def recover_quarantine(self) -> dict[str, Any]:
        """Quarantine orphan staging artifacts and safely return session to IDLE."""
        self._stop_event.set()
        if self._capture_thread is not None and self._capture_thread.is_alive():
            self._capture_thread.join(timeout=3.0)
        with self._lock:
            if self._writer is not None:
                self._writer.kill_hard()
                self._writer = None
            if self._sm.state in (SessionState.QUARANTINED, SessionState.IDLE):
                self._sm.transition(SessionState.RECOVERING, reason="recovery_requested")
            rec = recover_orphan_staging(self._output_dir, reason="explicit_recovery")
            self._chaos.c3_kill_writer_after_frames = 0
            if self._sm.state == SessionState.RECOVERING:
                self._sm.transition(SessionState.IDLE, reason="recovery_complete")
            self._sm.invalidate_preflight(reason="post_recovery_recheck_required")
            self._log_incident("recovery", f"Recovered {rec['recovered_count']} orphan staging run(s)")
            return rec

    def discard_last(self) -> dict[str, Any]:
        """Atomically remove the most recently committed episode."""
        with self._lock:
            if self._sm.state not in (SessionState.IDLE, SessionState.ARMED):
                raise InvalidStateError(f"Cannot discard while in state {self._sm.state.value}")
            with dataset_lock(self._output_dir):
                res = discard_last_episode(self._output_dir)
            if res.get("discarded"):
                self._log_incident("discard", f"Discarded episode #{res['episode_index']}")
            return res

    def latest_preview_jpegs(self, *, max_width: int = 384, quality: int = 72) -> dict[str, bytes]:
        """Encode preview JPEGs strictly on demand (zero work when no browser is watching)."""
        step = self._latest_step
        if step is None:
            with self._lock:
                if self._adapter.info().available:
                    self._live_preview_step += 1
                    step = self._adapter.read_step(
                        self._live_preview_step, self._live_preview_step / float(self._fps)
                    )
                    self._latest_step = step
        if step is None:
            return {}
        encoded: dict[str, bytes] = {}
        for cam_key, rgb in step.images.items():
            img = Image.fromarray(rgb)
            if img.width > max_width:
                new_h = max(1, int(img.height * (max_width / float(img.width))))
                img = img.resize((max_width, new_h), Image.Resampling.BILINEAR)
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=quality)
            encoded[cam_key] = buf.getvalue()
        return encoded

    def snapshot(self) -> dict[str, Any]:
        """Pure read-only state snapshot safe to call from GET /api/state and WebSocket."""
        with self._lock:
            episodes = list_committed_episodes(self._output_dir)
            quarantined = list_quarantined_runs(self._output_dir)
            preflight_dict = self._sm.preflight.to_dict() if self._sm.preflight else None
            cam_status = dict(self._latest_step.camera_status) if self._latest_step else {}
            joint_preview = (
                [round(float(v), 4) for v in self._latest_step.state.tolist()]
                if self._latest_step is not None
                else []
            )
            return {
                "app_version": APP_VERSION,
                "state": self._sm.state.value,
                "output_dir": str(self._output_dir),
                "task_prompt": self._task_prompt,
                "active_run_id": self._active_run_id,
                "active_episode_index": self._active_episode_index,
                "adapter": self._adapter.info().to_dict(),
                "available_adapters": [a.to_dict() for a in list_adapters(fps=self._fps)],
                "preflight": preflight_dict,
                "chaos": self._chaos.to_dict(),
                "telemetry": dict(self._latest_telemetry),
                "telemetry_history": list(self._telemetry_ring),
                "camera_status": cam_status,
                "joint_preview": joint_preview,
                "episodes": episodes,
                "quarantined_runs": quarantined,
                "incidents": list(self._incidents),
                "transitions": self._sm.history(limit=25),
                "last_receipt": self._last_receipt,
            }

    def shutdown(self) -> None:
        """Cleanly terminate any running capture thread, writer subprocess, and hardware handle."""
        self._stop_event.set()
        if self._capture_thread is not None and self._capture_thread.is_alive():
            self._capture_thread.join(timeout=3.0)
        with self._lock:
            if self._writer is not None:
                self._writer.kill_hard()
                self._writer = None
            self._adapter.close()
