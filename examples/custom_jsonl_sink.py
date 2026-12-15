"""Minimal custom JSONL DatasetSink plugin example (zero core edits required)."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

import numpy as np

from robocollect.sinks.protocol import (
    DatasetSink,
    EpisodeAllocation,
    SinkJobConfig,
    StagedEpisodeWriter,
)
from robocollect.sinks.registry import SinkRegistry


class _JsonlStagedWriter(StagedEpisodeWriter):
    def __init__(self, job: SinkJobConfig) -> None:
        self._path = Path(job.staging_dir) / f"episode_{job.allocation.episode_index:06d}.jsonl"
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._fp = self._path.open("w", encoding="utf-8")
        self._frames = 0

    def write_step(
        self, timestamp_s: float, state: np.ndarray, action: np.ndarray, images: dict[str, Any]
    ) -> None:
        rec = {
            "ts": round(float(timestamp_s), 6),
            "state": [round(float(x), 5) for x in state.tolist()],
            "action": [round(float(x), 5) for x in action.tolist()],
            "cameras": sorted(images.keys()),
        }
        self._fp.write(json.dumps(rec) + "\n")
        self._frames += 1

    def finalize_staging(self) -> dict[str, Any]:
        self._fp.close()
        return {"filename": self._path.name, "frames": self._frames}

    def close(self) -> None:
        if not self._fp.closed:
            self._fp.close()


class CustomJsonlSink(DatasetSink):
    """Lightweight JSONL storage sink demonstrating DatasetSink extensibility."""

    @property
    def sink_id(self) -> str:
        return "custom_jsonl"

    @property
    def label(self) -> str:
        return "Custom JSONL Sink (Example)"

    def next_allocation(self, dataset_root: Path, task_prompt: str) -> EpisodeAllocation:
        _ = task_prompt
        existing = self.list_episodes(dataset_root)
        return EpisodeAllocation(
            episode_index=len(existing),
            global_index_start=sum(int(e["length"]) for e in existing),
            task_index=0,
        )

    def open_staging(self, job: SinkJobConfig) -> StagedEpisodeWriter:
        return _JsonlStagedWriter(job)

    def commit_staged(
        self, dataset_root: Path, staging_dir: Path, job: SinkJobConfig, payload: dict[str, Any]
    ) -> dict[str, Any]:
        ep_dir = dataset_root / "jsonl_episodes"
        ep_dir.mkdir(parents=True, exist_ok=True)
        src = staging_dir / str(payload["filename"])
        dst = ep_dir / str(payload["filename"])
        os.replace(src, dst)
        shutil.rmtree(staging_dir, ignore_errors=True)
        return {
            "sink_id": self.sink_id,
            "episode_index": job.allocation.episode_index,
            "frames": int(payload["frames"]),
            "path": str(dst),
        }

    def discard_last(self, dataset_root: Path) -> dict[str, Any]:
        files = sorted((dataset_root / "jsonl_episodes").glob("episode_*.jsonl"))
        if not files:
            return {"discarded": False, "reason": "no_episodes"}
        last = files[-1]
        ep_idx = int(last.stem.split("_")[-1])
        last.unlink()
        return {"discarded": True, "episode_index": ep_idx}

    def list_episodes(self, dataset_root: Path) -> list[dict[str, Any]]:
        ep_dir = dataset_root / "jsonl_episodes"
        if not ep_dir.exists():
            return []
        items: list[dict[str, Any]] = []
        for path in sorted(ep_dir.glob("episode_*.jsonl")):
            ep_idx = int(path.stem.split("_")[-1])
            lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
            items.append({"episode_index": ep_idx, "tasks": ["custom_jsonl"], "length": len(lines)})
        return items


def register_sink(registry: SinkRegistry) -> None:
    """Entry-point callback compatible with robocollect.sinks."""
    registry.register("custom_jsonl", CustomJsonlSink)
