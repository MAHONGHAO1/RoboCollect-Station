"""Zero-intrusion read-only Companion Watch Mode for LeRobot (v2.1/v3.0) and HDF5 directories."""

from __future__ import annotations

from .loaders import EpisodeRef, detect_watch_format, discover_episodes, load_episode_sample
from .stability import FileStabilityTracker
from .watcher import CompanionWatchController

__all__ = [
    "CompanionWatchController",
    "EpisodeRef",
    "FileStabilityTracker",
    "detect_watch_format",
    "discover_episodes",
    "load_episode_sample",
]
