"""Parent-side IPC handle owning one spawned writer subprocess and bounded queues."""

from __future__ import annotations

import contextlib
import multiprocessing as mp
import queue
import time
from typing import Any

import numpy as np

from ..sinks.protocol import SinkJobConfig
from .writer_process import writer_process_main


class IsolatedWriterHandle:
    """Manages one spawned writer subprocess with ready handshake and hang-free shutdown."""

    def __init__(
        self,
        job: SinkJobConfig,
        *,
        initial_delay_ms: float = 0.0,
        queue_capacity: int = 64,
    ) -> None:
        self.job = job
        self.queue_capacity = max(4, int(queue_capacity))
        ctx = mp.get_context("spawn")
        self._frame_queue: Any = ctx.Queue(maxsize=self.queue_capacity)
        self._status_queue: Any = ctx.Queue(maxsize=128)
        self._process = ctx.Process(
            target=writer_process_main,
            args=(job, initial_delay_ms, self._frame_queue, self._status_queue),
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
        while time.monotonic() < deadline and self._process.is_alive():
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
        with contextlib.suppress(queue.Full, ValueError, OSError):
            self._frame_queue.put_nowait(("set_delay", float(delay_ms)))

    def poll_status(self) -> dict[str, Any] | None:
        if self._closed:
            return None
        latest: dict[str, Any] | None = None
        while True:
            try:
                msg = self._status_queue.get_nowait()
            except (queue.Empty, ValueError, OSError):
                break
            latest = msg
            self._apply_status_msg(msg)
        return latest

    def _apply_status_msg(self, msg: dict[str, Any]) -> None:
        kind = msg.get("type")
        if kind == "heartbeat":
            self.frames_written = int(msg.get("frames_written", self.frames_written))
            self.last_rss_mb = float(msg.get("rss_mb", self.last_rss_mb))
            self.last_cpu_pct = float(msg.get("cpu_pct", self.last_cpu_pct))
        elif kind == "done":
            self.frames_written = int(msg.get("frames_written", self.frames_written))
            self.last_rss_mb = float(msg.get("rss_mb", self.last_rss_mb))
            self.done_payload = msg

    def _close_queues(self) -> None:
        self._closed = True
        for q in (self._frame_queue, self._status_queue):
            with contextlib.suppress(Exception):
                q.cancel_join_thread()
            with contextlib.suppress(Exception):
                q.close()

    def kill_hard(self) -> None:
        if self._process.is_alive():
            self._process.kill()
            self._process.join(timeout=3.0)
        self._close_queues()

    def _send_eof(self, timeout_s: float) -> None:
        deadline = time.monotonic() + min(5.0, timeout_s)
        while self._process.is_alive() and time.monotonic() < deadline:
            try:
                self._frame_queue.put(None, timeout=0.2)
                return
            except queue.Full:
                self.poll_status()

    def finish(self, *, timeout_s: float = 30.0) -> dict[str, Any]:
        if self._process.is_alive():
            self._send_eof(timeout_s)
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
