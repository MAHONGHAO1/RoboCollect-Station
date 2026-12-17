"""Storage sink protocol decoupling writer IPC from concrete dataset formats."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from ..adapters.protocol import AdapterInfo
from .commit_plan import CommitPlan


@dataclass(frozen=True)
class EpisodeAllocation:
    """Contiguous indices allocated for an upcoming episode."""

    episode_index: int
    global_index_start: int
    task_index: int


@dataclass(frozen=True)
class SinkJobConfig:
    """Picklable job descriptor passed across spawn IPC to the active DatasetSink."""

    sink_id: str
    run_id: str
    dataset_root: str
    staging_dir: str
    adapter_info: AdapterInfo
    allocation: EpisodeAllocation
    task_prompt: str
    sink_factory_path: str = ""


class StagedEpisodeWriter(ABC):
    """Streaming per-episode writer operating exclusively inside an isolated staging dir."""

    @abstractmethod
    def write_step(
        self,
        timestamp_s: float,
        state: np.ndarray,
        action: np.ndarray,
        images: dict[str, np.ndarray],
    ) -> None:
        """Persist one synchronized sample incrementally with O(1) image memory."""

    @abstractmethod
    def finalize_staging(self) -> dict[str, Any]:
        """Flush encoders/tables in staging and return commit payload for DatasetSink."""

    @abstractmethod
    def close(self) -> None:
        """Release open file/encoder handles safely."""


class DatasetSink(ABC):
    """Pluggable dataset format backend (e.g. LeRobot v2.1, future v3.0 / HDF5 / MCAP)."""

    @property
    @abstractmethod
    def sink_id(self) -> str:
        """Stable identifier registered in SinkRegistry."""

    @property
    @abstractmethod
    def label(self) -> str:
        """Human-readable format label."""

    @abstractmethod
    def next_allocation(self, dataset_root: Path, task_prompt: str) -> EpisodeAllocation:
        """Compute next contiguous episode/frame/task indices (read-only)."""

    @abstractmethod
    def open_staging(self, job: SinkJobConfig) -> StagedEpisodeWriter:
        """Open a streaming StagedEpisodeWriter inside job.staging_dir."""

    @abstractmethod
    def commit_staged(
        self,
        dataset_root: Path,
        staging_dir: Path,
        job: SinkJobConfig,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Atomically promote staged files into committed dataset_root (caller holds lock)."""

    def plan_commit(
        self,
        dataset_root: Path,
        staging_dir: Path,
        job: SinkJobConfig,
        payload: dict[str, Any],
    ) -> CommitPlan | None:
        """Describe the commit (moves + new meta contents) for the crash-safe WAL protocol.

        ``payload`` may carry ``"sidecars"`` (calibration / sync_audit row) to commit atomically
        with the episode. Returning None (the default) makes the writer fall back to
        ``commit_staged`` without roll-forward guarantees.
        """
        _ = (dataset_root, staging_dir, job, payload)
        return None

    def quarantine_unreferenced(self, dataset_root: Path, dest_dir: Path) -> list[str]:
        """Start-up consistency sweep: move unreferenced files under dest_dir (caller holds lock).

        Returns the dataset-relative paths moved. Default: nothing to sweep.
        """
        _ = (dataset_root, dest_dir)
        return []

    @abstractmethod
    def discard_last(self, dataset_root: Path) -> dict[str, Any]:
        """Atomically remove the most recently committed episode (caller holds lock)."""

    @abstractmethod
    def list_episodes(self, dataset_root: Path) -> list[dict[str, Any]]:
        """Read-only summary of committed episodes."""
