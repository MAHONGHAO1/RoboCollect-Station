"""Per-episode video invariants: presence and frame count (decoded or container metadata)."""

from __future__ import annotations

from pathlib import Path

import av

from .report import VerifyReport


def _count_decoded(path: Path) -> int:
    with av.open(str(path), mode="r") as container:
        return sum(1 for _ in container.decode(video=0))


def _count_metadata(path: Path) -> int:
    with av.open(str(path), mode="r") as container:
        stream = container.streams.video[0]
        declared = int(stream.frames or 0)
        if declared > 0:
            return declared
        return sum(1 for pkt in container.demux(stream) if pkt.size and pkt.dts is not None)


def count_video_frames(path: Path, *, decode: bool) -> int:
    """Count video frames by full decode, or cheaply from container metadata / packets."""
    return _count_decoded(path) if decode else _count_metadata(path)


def check_video(
    path: Path, *, camera: str, episode_index: int, length: int, decode: bool, report: VerifyReport
) -> None:
    """Validate one camera video of one episode."""
    if not path.is_file():
        report.add("video_missing", f"{camera}: {path.name} not found", episode_index)
        return
    try:
        frames = count_video_frames(path, decode=decode)
    except Exception as exc:
        report.add("video_length_mismatch", f"{camera}: unreadable video ({exc})", episode_index)
        return
    if frames != length:
        mode = "decoded" if decode else "metadata"
        report.add(
            "video_length_mismatch",
            f"{camera}: {mode} frames={frames}, episode length={length}",
            episode_index,
        )
