"""Structured result types for the LeRobot v2.1 dataset invariant checker."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

ISSUE_CODES: tuple[str, ...] = (
    "info_missing",
    "info_totals_mismatch",
    "episode_index_gap",
    "parquet_missing",
    "length_mismatch",
    "frame_index_invalid",
    "global_index_invalid",
    "task_index_invalid",
    "timestamp_grid",
    "video_missing",
    "video_length_mismatch",
    "stats_missing",
    "orphan_file",
    "hash_mismatch",
)
WARNING_CODES: tuple[str, ...] = ("staging_leftover",)


@dataclass(frozen=True)
class VerifyIssue:
    """One violated dataset invariant (or warning) with optional episode attribution."""

    code: str
    episode_index: int | None
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "episode_index": self.episode_index, "detail": self.detail}


@dataclass
class VerifyReport:
    """Aggregated verification outcome; ``ok`` is True iff there are no blocking issues."""

    root: str
    issues: list[VerifyIssue] = field(default_factory=list)
    warnings: list[VerifyIssue] = field(default_factory=list)
    episodes_checked: int = 0

    @property
    def ok(self) -> bool:
        return not self.issues

    def add(self, code: str, detail: str, episode_index: int | None = None) -> None:
        issue = VerifyIssue(code=code, episode_index=episode_index, detail=detail)
        if code in WARNING_CODES:
            self.warnings.append(issue)
        else:
            self.issues.append(issue)

    def codes(self) -> set[str]:
        return {issue.code for issue in self.issues}

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "root": self.root,
            "episodes_checked": self.episodes_checked,
            "issue_codes": sorted(self.codes()),
            "issues": [issue.to_dict() for issue in self.issues],
            "warnings": [issue.to_dict() for issue in self.warnings],
        }
