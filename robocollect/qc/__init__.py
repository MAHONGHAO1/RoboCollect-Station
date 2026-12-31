"""Pure-NumPy capture-time QC engine, 3-tier desk kinematics, and coverage tracker."""

from __future__ import annotations

from .coverage import CoverageTracker
from .kinematics import DeskBounds, extract_desk_xy
from .runner import EpisodeQCEngine
from .types import (
    CheckFinding,
    CoverageSnapshot,
    EpisodeQCReport,
    EpisodeSample,
    QCThresholds,
    TrafficLight,
)

__all__ = [
    "CheckFinding",
    "CoverageSnapshot",
    "CoverageTracker",
    "DeskBounds",
    "EpisodeQCEngine",
    "EpisodeQCReport",
    "EpisodeSample",
    "QCThresholds",
    "TrafficLight",
    "extract_desk_xy",
]
