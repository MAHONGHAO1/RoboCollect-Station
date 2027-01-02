"""Wave 2 continuous shift loop: auto-cycle, reset-phase writer pre-spawn, hotkeys/foot-pedal."""

from __future__ import annotations

import queue
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from .session import EdgeSessionController
from .state_machine import SessionState
from .writer_ipc import IsolatedWriterHandle


class ShiftCommand(str, Enum):
    """Operator hotkey / USB foot-pedal actions accepted during a continuous capture shift."""

    FINISH_EARLY = "finish_early"  # Right Arrow
    DISCARD_RETRY = "discard_retry"  # Left Arrow
    APPROVE_OVERRIDE = "approve_override"  # Enter
    STOP_SHIFT = "stop_shift"  # Esc


@dataclass(frozen=True)
class ShiftLoopConfig:
    """Configuration for an automated multi-episode real-robot capture shift."""

    num_episodes: int = 50
    episode_time_s: float = 20.0
    reset_time_s: float = 3.0
    task_prompt: str = "real_teleop_task"
    prewarm_writer: bool = True
    poll_interval_s: float = 0.02


@dataclass
class ShiftLoopReport:
    """Summary emitted when a continuous shift finishes or stops early."""

    target_episodes: int
    committed_episodes: int = 0
    discarded_episodes: int = 0
    override_episodes: int = 0
    prewarmed_starts: int = 0
    stopped_early: bool = False
    events: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "target_episodes": self.target_episodes,
            "committed_episodes": self.committed_episodes,
            "discarded_episodes": self.discarded_episodes,
            "override_episodes": self.override_episodes,
            "prewarmed_starts": self.prewarmed_starts,
            "stopped_early": self.stopped_early,
            "events": list(self.events),
        }


class ShiftLoopRunner:
    """Coordinates continuous episode/reset cycles with writer pre-spawn and hotkey control."""

    def __init__(
        self,
        controller: EdgeSessionController,
        config: ShiftLoopConfig,
        *,
        on_event: Callable[[str, dict[str, Any]], None] | None = None,
    ) -> None:
        self._ctrl = controller
        self._cfg = config
        self._on_event = on_event
        self._cmd_q: queue.Queue[ShiftCommand] = queue.Queue()

    def push_command(self, cmd: ShiftCommand) -> None:
        """Deliver a keyboard/foot-pedal action (thread-safe)."""
        self._cmd_q.put_nowait(cmd)

    def _emit(self, report: ShiftLoopReport, kind: str, payload: dict[str, Any]) -> None:
        report.events.append({"kind": kind, **payload})
        if self._on_event is not None:
            self._on_event(kind, payload)

    def _drain_cmd(self) -> ShiftCommand | None:
        try:
            return self._cmd_q.get_nowait()
        except queue.Empty:
            return None

    def _wait_episode_window(self) -> ShiftCommand | None:
        deadline = time.monotonic() + self._cfg.episode_time_s
        while time.monotonic() < deadline:
            cmd = self._drain_cmd()
            if cmd in (
                ShiftCommand.FINISH_EARLY,
                ShiftCommand.DISCARD_RETRY,
                ShiftCommand.STOP_SHIFT,
            ):
                return cmd
            if self._ctrl.state == SessionState.QUARANTINED:
                return ShiftCommand.STOP_SHIFT
            time.sleep(self._cfg.poll_interval_s)
        return None

    def _resolve_review_pending(self, report: ShiftLoopReport) -> bool:
        """Wait for operator decision on a RED episode; return True to continue shift."""
        self._emit(report, "review_pending", {"state": self._ctrl.state.value})
        while self._ctrl.state == SessionState.REVIEW_PENDING:
            cmd = self._drain_cmd()
            if cmd == ShiftCommand.STOP_SHIFT:
                self._ctrl.discard_pending_review()
                report.discarded_episodes += 1
                report.stopped_early = True
                return False
            if cmd == ShiftCommand.APPROVE_OVERRIDE:
                self._ctrl.approve_pending_review(reason="shift_hotkey_override")
                report.override_episodes += 1
                report.committed_episodes += 1
                return True
            if cmd == ShiftCommand.DISCARD_RETRY:
                self._ctrl.discard_pending_review()
                report.discarded_episodes += 1
                return True
            time.sleep(self._cfg.poll_interval_s)
        return True

    def _wait_reset_and_prewarm(
        self, remaining: int, report: ShiftLoopReport
    ) -> tuple[IsolatedWriterHandle | None, bool]:
        prewarmed: IsolatedWriterHandle | None = None
        if remaining > 0 and self._cfg.prewarm_writer:
            prewarmed = self._ctrl.prewarm_next_writer()
        deadline = time.monotonic() + self._cfg.reset_time_s
        while time.monotonic() < deadline:
            cmd = self._drain_cmd()
            if cmd == ShiftCommand.STOP_SHIFT:
                if prewarmed is not None:
                    prewarmed.kill_hard()
                report.stopped_early = True
                return None, False
            if cmd == ShiftCommand.FINISH_EARLY:
                break
            time.sleep(self._cfg.poll_interval_s)
        return prewarmed, True

    def _pop_boundary_cmd(self) -> ShiftCommand | None:
        while True:
            late = self._drain_cmd()
            if late is None:
                return None
            if late in (ShiftCommand.DISCARD_RETRY, ShiftCommand.STOP_SHIFT):
                return late

    def _run_one_episode(
        self, report: ShiftLoopReport, prewarmed: IsolatedWriterHandle | None
    ) -> bool:
        used_prewarm = prewarmed is not None and prewarmed.is_alive()
        self._ctrl.start_recording(
            task_prompt=self._cfg.task_prompt, prewarmed_writer=prewarmed
        )
        if used_prewarm:
            report.prewarmed_starts += 1
        self._emit(report, "episode_started", {"committed": report.committed_episodes})

        cmd = self._wait_episode_window()
        res = self._ctrl.stop_recording()
        if cmd is None:
            cmd = self._pop_boundary_cmd()

        if cmd == ShiftCommand.DISCARD_RETRY:
            if self._ctrl.state == SessionState.REVIEW_PENDING:
                self._ctrl.discard_pending_review()
            elif res.get("ok"):
                self._ctrl.discard_last()
            report.discarded_episodes += 1
            self._emit(report, "episode_discarded", {"reason": "operator_hotkey"})
        elif self._ctrl.state == SessionState.REVIEW_PENDING:
            if not self._resolve_review_pending(report):
                return False
        elif res.get("ok"):
            report.committed_episodes += 1
            self._emit(
                report, "episode_committed", {"committed": report.committed_episodes}
            )

        if cmd == ShiftCommand.STOP_SHIFT:
            report.stopped_early = True
            return False
        return True

    def run(self) -> ShiftLoopReport:
        """Run until ``num_episodes`` are committed or STOP_SHIFT is received."""
        report = ShiftLoopReport(target_episodes=self._cfg.num_episodes)
        if self._ctrl.state != SessionState.ARMED:
            pf = self._ctrl.run_preflight()
            if not pf.passed:
                self._emit(report, "preflight_failed", pf.to_dict())
                report.stopped_early = True
                return report

        prewarmed: IsolatedWriterHandle | None = None
        try:
            while report.committed_episodes < self._cfg.num_episodes:
                keep_going = self._run_one_episode(report, prewarmed)
                prewarmed = None
                if not keep_going:
                    break
                remaining = self._cfg.num_episodes - report.committed_episodes
                if remaining > 0:
                    prewarmed, keep_going = self._wait_reset_and_prewarm(remaining, report)
                    if not keep_going:
                        break
        finally:
            if prewarmed is not None:
                prewarmed.kill_hard()
        return report
