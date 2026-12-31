"""Orchestrates Checks 1-5 + coverage guidance into a <=1s traffic-light EpisodeQCReport."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .checks_motion import check_motion_quality
from .checks_sync_signal import check_signal_health, check_sync_and_drops
from .checks_vision import check_vision_quality
from .coverage import CoverageTracker
from .types import (
    CheckFinding,
    CoverageSnapshot,
    EpisodeQCReport,
    EpisodeSample,
    QCThresholds,
    TrafficLight,
)


def _compute_verdict(findings: list[CheckFinding]) -> tuple[TrafficLight, int]:
    fails = [f for f in findings if f.severity == "fail"]
    warns = [f for f in findings if f.severity == "warn"]
    score = max(0, 100 - 35 * len(fails) - 12 * len(warns))
    if fails:
        return "red", min(score, 59)
    if warns:
        return "yellow", min(score, 88)
    return "green", score


def _build_headlines(
    light: TrafficLight,
    score: int,
    findings: list[CheckFinding],
    cov: CoverageSnapshot,
) -> tuple[str, str]:
    if light == "red":
        top = next((f for f in findings if f.severity == "fail"), findings[0])
        return (
            f"红灯（{score}分）· {top.summary_zh}，建议作废重录",
            f"RED ({score}) · {top.summary_en} — retry recommended",
        )
    if light == "yellow":
        top = next((f for f in findings if f.severity == "warn"), findings[0])
        return (
            f"黄灯（{score}分）· {top.summary_zh}；下一条建议放{cov.cold_zone_zh}",
            f"YELLOW ({score}) · {top.summary_en}; next: {cov.cold_zone_en}",
        )
    return (
        f"绿灯（{score}分）· 覆盖率 {cov.coverage_pct:.0f}%，下一条建议放{cov.cold_zone_zh}",
        f"GREEN ({score}) · Coverage {cov.coverage_pct:.0f}%, next: {cov.cold_zone_en}",
    )


def append_qc_ledger(ledger_path: Path, report: EpisodeQCReport) -> None:
    """Append one episode QC report as a single JSON line."""
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(report.to_dict(), ensure_ascii=False) + "\n")


def load_qc_ledger(ledger_path: Path, *, limit: int = 100) -> list[dict[str, Any]]:
    """Read-only tail loader for persisted qc_ledger.jsonl entries."""
    if not ledger_path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    try:
        for line in ledger_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item = json.loads(line)
            if isinstance(item, dict):
                rows.append(item)
    except (OSError, ValueError):
        return rows[-limit:]
    return rows[-limit:]


class EpisodeQCEngine:
    """Runs all 5 capture-time deterministic checks and tracks live workspace coverage."""

    def __init__(
        self,
        *,
        thresholds: QCThresholds | None = None,
        state_dir: Path | None = None,
        ledger_path: Path | None = None,
    ) -> None:
        self.thresholds = thresholds or QCThresholds()
        self.coverage = CoverageTracker(state_dir=state_dir)
        self._ledger_path = ledger_path

    def evaluate(
        self,
        sample: EpisodeSample,
        *,
        persist: bool = True,
        update_coverage: bool = True,
    ) -> tuple[EpisodeQCReport, CoverageSnapshot]:
        """Evaluate one episode and return its traffic-light report and coverage snapshot."""
        t0 = time.perf_counter()
        findings: list[CheckFinding] = []
        findings.extend(check_sync_and_drops(sample, self.thresholds))
        findings.extend(check_signal_health(sample, self.thresholds))
        findings.extend(check_vision_quality(sample, self.thresholds))
        findings.extend(check_motion_quality(sample, self.thresholds))

        has_hard_fail = any(f.severity == "fail" for f in findings)
        if update_coverage and not has_hard_fail:
            cov_delta, conflicts, cov_snap, cov_findings = self.coverage.update(
                sample, self.thresholds
            )
            findings.extend(cov_findings)
        elif not has_hard_fail:
            cov_delta = 0
            conflicts, cov_findings = self.coverage.check_conflicts(sample, self.thresholds)
            findings.extend(cov_findings)
            cov_snap = self.coverage.snapshot(sample.task, conflicts=conflicts)
        else:
            cov_delta, conflicts = 0, []
            cov_snap = self.coverage.snapshot(sample.task)

        light, score = _compute_verdict(findings)
        headline_zh, headline_en = _build_headlines(light, score, findings, cov_snap)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        report = EpisodeQCReport(
            episode_index=sample.episode_index,
            task=sample.task,
            light=light,
            score=score,
            elapsed_ms=elapsed_ms,
            headline_zh=headline_zh,
            headline_en=headline_en,
            findings=findings,
            coverage_delta=cov_delta,
            conflict_with=conflicts,
            evaluated_at_iso=datetime.now(timezone.utc).isoformat(),
            source_path=sample.source_path,
        )
        if persist and self._ledger_path is not None:
            append_qc_ledger(self._ledger_path, report)
        return report, cov_snap

    def commit_override_coverage(self, sample: EpisodeSample) -> CoverageSnapshot:
        """Update coverage only after an operator explicitly overrides a red-light episode."""
        _, _, snap, _ = self.coverage.update(sample, self.thresholds)
        return snap
