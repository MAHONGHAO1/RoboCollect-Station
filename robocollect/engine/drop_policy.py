"""Tiered frame-drop policy: fill small capture gaps by repetition, reject large ones.

The capture loop tags every frame with its ``step_idx``; frames that never reach the writer
(bounded queue full) leave holes. ``GapFiller`` streams frames into a StagedEpisodeWriter and
fills each hole with a copy of the previous written step (state, action and every camera image,
so video frame count stays equal to the row count). Timestamps of filled rows continue the
1/fps grid. Whether the episode may be committed is decided at EOF from the drop ratio and the
longest run of consecutive drops.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..sinks.protocol import StagedEpisodeWriter

REJECT_REASON = "frame_drop_threshold_exceeded"


@dataclass(frozen=True)
class DropPolicy:
    """Thresholds deciding fill vs. reject (``missing / captured`` ratio and longest gap)."""

    max_ratio: float = 0.01
    max_gap: int = 2


@dataclass(frozen=True)
class DropDecision:
    """Outcome of the frame-drop policy for one episode."""

    captured: int
    dropped: int
    max_gap: int
    filled: list[int]
    rejected: bool

    def summary(self) -> dict[str, Any]:
        return {"filled_frames": list(self.filled), "dropped_frames": self.dropped}


@dataclass
class _LastStep:
    step_idx: int
    timestamp_s: float
    state: np.ndarray
    action: np.ndarray
    images: dict[str, np.ndarray] = field(default_factory=dict)


class GapFiller:
    """Writes frames in step order, repeating the previous step into every missing slot."""

    def __init__(self, staged: StagedEpisodeWriter, *, fps: int, policy: DropPolicy) -> None:
        self._staged = staged
        self._dt = 1.0 / float(max(1, fps))
        self._policy = policy
        self._last: _LastStep | None = None
        self.received = 0
        self.rows = 0
        self.filled: list[int] = []
        self.max_gap = 0
        self.gap_exceeded = False

    @property
    def writing(self) -> bool:
        """False once the gap limit is exceeded: the episode is doomed, stop encoding."""
        return not self.gap_exceeded

    def _note_gap(self, gap: int) -> None:
        self.max_gap = max(self.max_gap, gap)
        if gap > self._policy.max_gap:
            self.gap_exceeded = True

    def _write(self, step_idx: int, ts: float, last: _LastStep, *, filled: bool) -> None:
        self._staged.write_step(round(ts, 6), last.state, last.action, last.images)
        self.rows += 1
        if filled:
            self.filled.append(step_idx)

    def _fill_range(self, start: int, stop: int, src: _LastStep, anchor: _LastStep) -> None:
        """Fill slots ``start..stop-1`` with ``src`` data, timestamps relative to ``anchor``."""
        for slot in range(start, stop):
            ts = anchor.timestamp_s + (slot - anchor.step_idx) * self._dt
            self._write(slot, ts, src, filled=True)

    def on_frame(
        self,
        step_idx: int,
        timestamp_s: float,
        state: np.ndarray,
        action: np.ndarray,
        images: dict[str, np.ndarray],
    ) -> bool:
        """Consume one received frame; returns True when rows were written to staging."""
        prev_idx = self._last.step_idx if self._last is not None else -1
        if step_idx <= prev_idx:
            return False
        self.received += 1
        current = _LastStep(step_idx, float(timestamp_s), state, action, images)
        gap = step_idx - prev_idx - 1
        if gap > 0:
            self._note_gap(gap)
        if not self.writing:
            self._last = current
            return False
        if gap > 0:
            src = self._last if self._last is not None else current
            self._fill_range(prev_idx + 1, step_idx, src, current)
        self._write(step_idx, current.timestamp_s, current, filled=False)
        self._last = current
        return True

    def on_eof(self, captured: int | None) -> DropDecision:
        """Fill trailing drops and decide; ``captured`` is the parent's captured step count."""
        last = self._last
        last_idx = last.step_idx if last is not None else -1
        total = max(int(captured) if captured is not None else 0, last_idx + 1)
        trailing = total - (last_idx + 1)
        if trailing > 0 and last is not None:
            self._note_gap(trailing)
            if self.writing:
                self._fill_range(last_idx + 1, total, last, last)
        dropped = total - self.received
        ratio = dropped / float(total) if total > 0 else 0.0
        rejected = dropped > 0 and (self.gap_exceeded or ratio > self._policy.max_ratio)
        return DropDecision(
            captured=total,
            dropped=dropped,
            max_gap=self.max_gap,
            filled=sorted(self.filled),
            rejected=rejected,
        )
