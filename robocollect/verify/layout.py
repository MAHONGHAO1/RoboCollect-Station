"""Read-only loader for LeRobot v2.1 metadata (independent of the writer implementation)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .report import VerifyReport

DEFAULT_DATA_PATH = "data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet"
DEFAULT_VIDEO_PATH = "videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4"
DEFAULT_CHUNKS_SIZE = 1000
STAGING_DIR_NAME = ".robocollect_staging"
MANIFEST_NAME = "sha256sums.json"
CONTENT_DIRS: tuple[str, ...] = ("data", "videos")


class MetaReadError(ValueError):
    """Raised when a metadata file exists but cannot be parsed."""


def read_jsonl_strict(path: Path) -> list[dict[str, Any]]:
    """Parse newline-delimited JSON objects; a missing file yields an empty list."""
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    try:
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            if line.strip():
                row = json.loads(line)
                if not isinstance(row, dict):
                    raise MetaReadError(f"{path.name}: non-object line")
                rows.append(row)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MetaReadError(f"{path.name}: {exc}") from exc
    return rows


def _read_info(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _has_content_files(root: Path) -> bool:
    for folder in CONTENT_DIRS:
        base = root / folder
        if base.is_dir() and any(p.is_file() for p in base.rglob("*")):
            return True
    return False


def _declared_cameras(info: dict[str, Any]) -> list[str]:
    features = info.get("features")
    if not isinstance(features, dict):
        return []
    return [
        key
        for key, spec in features.items()
        if isinstance(spec, dict) and spec.get("dtype") == "video"
    ]


@dataclass
class DatasetLayout:
    """Parsed metadata view of one LeRobot v2.1 dataset root."""

    root: Path
    info: dict[str, Any]
    episodes: list[dict[str, Any]]
    tasks: list[dict[str, Any]]
    stats: list[dict[str, Any]]
    fps: float
    cameras: list[str]

    def _chunk(self, episode_index: int) -> int:
        size = self.info.get("chunks_size", DEFAULT_CHUNKS_SIZE)
        size = int(size) if isinstance(size, int) and size > 0 else DEFAULT_CHUNKS_SIZE
        return episode_index // size

    def parquet_rel(self, episode_index: int) -> str:
        template = str(self.info.get("data_path") or DEFAULT_DATA_PATH)
        chunk = self._chunk(episode_index)
        try:
            return template.format(episode_chunk=chunk, episode_index=episode_index)
        except (KeyError, IndexError, ValueError):
            return DEFAULT_DATA_PATH.format(episode_chunk=chunk, episode_index=episode_index)

    def video_rel(self, camera: str, episode_index: int) -> str:
        template = str(self.info.get("video_path") or DEFAULT_VIDEO_PATH)
        chunk = self._chunk(episode_index)
        fields = {"episode_chunk": chunk, "video_key": camera, "episode_index": episode_index}
        try:
            return template.format(**fields)
        except (KeyError, IndexError, ValueError):
            return DEFAULT_VIDEO_PATH.format(**fields)

    def task_indices(self) -> set[int]:
        out: set[int] = set()
        for row in self.tasks:
            value = row.get("task_index")
            if isinstance(value, int):
                out.add(value)
        return out


def _load_jsonl_or_report(path: Path, code: str, report: VerifyReport) -> list[dict[str, Any]]:
    try:
        return read_jsonl_strict(path)
    except MetaReadError as exc:
        report.add(code, f"unreadable: {exc}")
        return []


def load_layout(root: Path, report: VerifyReport) -> DatasetLayout | None:
    """Load metadata; returns None (after reporting) when no structural checks are possible.

    A directory with no ``meta/info.json``, no episodes and no data/video files is treated as an
    empty-but-valid dataset (e.g. a session where nothing was ever committed).
    """
    meta = root / "meta"
    info_path = meta / "info.json"
    episodes = _load_jsonl_or_report(meta / "episodes.jsonl", "episode_index_gap", report)
    if not info_path.is_file():
        if episodes or _has_content_files(root) or not root.is_dir():
            report.add("info_missing", f"{info_path.as_posix()} not found")
        return None
    info = _read_info(info_path)
    if info is None:
        report.add("info_missing", "meta/info.json is unreadable or not a JSON object")
        return None
    fps_raw = info.get("fps")
    fps = float(fps_raw) if isinstance(fps_raw, (int, float)) and fps_raw > 0 else 0.0
    if fps <= 0.0:
        report.add("info_missing", "meta/info.json lacks a positive 'fps'")
        return None
    return DatasetLayout(
        root=root,
        info=info,
        episodes=episodes,
        tasks=_load_jsonl_or_report(meta / "tasks.jsonl", "task_index_invalid", report),
        stats=_load_jsonl_or_report(meta / "episodes_stats.jsonl", "stats_missing", report),
        fps=fps,
        cameras=_declared_cameras(info),
    )
