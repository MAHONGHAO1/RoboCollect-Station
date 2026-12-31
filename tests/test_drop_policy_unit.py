"""Focused unit tests for GapFiller edge cases (all dropped, leading/trailing gaps)."""

from __future__ import annotations

from typing import Any

import numpy as np

from robocollect.engine.drop_policy import DropPolicy, GapFiller
from robocollect.sinks.protocol import StagedEpisodeWriter


class _RecordingWriter(StagedEpisodeWriter):
    def __init__(self) -> None:
        self.rows: list[tuple[float, np.ndarray, np.ndarray]] = []

    def write_step(
        self,
        timestamp_s: float,
        state: np.ndarray,
        action: np.ndarray,
        images: dict[str, np.ndarray],
    ) -> None:
        _ = images
        self.rows.append((timestamp_s, state.copy(), action.copy()))

    def finalize_staging(self) -> dict[str, Any]:
        return {"frame_count": len(self.rows)}

    def close(self) -> None:
        return None


def test_gap_filler_rejects_when_all_frames_dropped_under_gap_limit() -> None:
    writer = _RecordingWriter()
    filler = GapFiller(writer, fps=30, policy=DropPolicy(max_ratio=1.0, max_gap=2))
    decision = filler.on_eof(captured=5)
    assert decision.captured == 5
    assert decision.dropped == 5
    assert decision.max_gap == 5
    assert decision.rejected is True
    assert writer.rows == []


def test_gap_filler_handles_leading_and_trailing_drops_on_grid() -> None:
    writer = _RecordingWriter()
    filler = GapFiller(writer, fps=10, policy=DropPolicy(max_ratio=0.8, max_gap=2))
    s1 = np.array([1.0], dtype=np.float32)
    a1 = np.array([10.0], dtype=np.float32)
    s3 = np.array([3.0], dtype=np.float32)
    a3 = np.array([30.0], dtype=np.float32)
    img = {"cam": np.zeros((2, 2, 3), dtype=np.uint8)}

    assert filler.on_frame(1, 0.1, s1, a1, img) is True
    assert filler.on_frame(3, 0.3, s3, a3, img) is True
    decision = filler.on_eof(captured=5)

    assert decision.rejected is False
    assert decision.filled == [0, 2, 4]
    assert [round(r[0], 4) for r in writer.rows] == [0.0, 0.1, 0.2, 0.3, 0.4]
    assert [float(r[1][0]) for r in writer.rows] == [1.0, 1.0, 1.0, 3.0, 3.0]
