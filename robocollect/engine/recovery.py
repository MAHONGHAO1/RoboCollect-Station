"""Crash recovery & orphan staging quarantine using single-source SessionPaths."""

from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .file_lock import dataset_lock
from .paths import SessionPaths


def list_quarantined_runs(dataset_root: Path) -> list[dict[str, Any]]:
    """Read-only list of previously quarantined crashed runs."""
    qroot = SessionPaths.from_raw(dataset_root).quarantine_root
    if not qroot.is_dir():
        return []
    entries: list[dict[str, Any]] = []
    for child in sorted(qroot.iterdir()):
        report = child / "quarantine_report.json"
        if report.is_file():
            try:
                entries.append(json.loads(report.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                entries.append({"run_id": child.name, "reason": "unreadable_report"})
    return entries


def list_pending_staging(dataset_root: Path) -> list[str]:
    """Return names of uncommitted staging directories currently present on disk."""
    sroot = SessionPaths.from_raw(dataset_root).staging_root
    if not sroot.is_dir():
        return []
    return sorted(p.name for p in sroot.iterdir() if p.is_dir())


def _read_wal_safe(staging_run: Path) -> dict[str, Any]:
    wal_path = staging_run / "wal.json"
    if not wal_path.is_file():
        return {}
    try:
        data = json.loads(wal_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"raw_wal_corrupt": True}
    except (OSError, ValueError):
        return {"raw_wal_corrupt": True}


def _quarantine_run(paths: SessionPaths, staging_run: Path, reason: str) -> dict[str, Any]:
    """Move one staging run into quarantine and write its audit report (caller holds lock)."""
    paths.quarantine_root.mkdir(parents=True, exist_ok=True)
    wal_data = _read_wal_safe(staging_run)
    dest = paths.quarantine_root / staging_run.name
    if dest.exists():
        suffix = int(datetime.now(timezone.utc).timestamp())
        dest = paths.quarantine_root / f"{staging_run.name}_{suffix}"
    shutil.move(str(staging_run), str(dest))
    files = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file())
    report = {
        "run_id": staging_run.name,
        "quarantined_at_iso": datetime.now(timezone.utc).isoformat(),
        "reason": reason,
        "wal": wal_data,
        "files_preserved": files,
    }
    (dest / "quarantine_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return report


def quarantine_staging_run(dataset_root: Path, run_id: str, *, reason: str) -> dict[str, Any]:
    """Quarantine one specific staging run (e.g. an episode rejected by the drop policy)."""
    paths = SessionPaths.from_raw(dataset_root)
    if not run_id:
        return {}
    with dataset_lock(paths.root):
        staging_run = paths.run_staging_dir(run_id)
        if not staging_run.is_dir():
            return {}
        return _quarantine_run(paths, staging_run, reason)


def recover_orphan_staging(
    dataset_root: Path, *, reason: str = "crash_recovery"
) -> dict[str, Any]:
    """Move uncommitted staging runs into quarantine with structured audit reports."""
    paths = SessionPaths.from_raw(dataset_root)
    recovered: list[dict[str, Any]] = []

    with dataset_lock(paths.root):
        if not paths.staging_root.is_dir():
            return {"recovered_count": 0, "runs": [], "dataset_clean": True}
        for staging_run in sorted(paths.staging_root.iterdir()):
            if staging_run.is_dir():
                recovered.append(_quarantine_run(paths, staging_run, reason))

    return {"recovered_count": len(recovered), "runs": recovered, "dataset_clean": True}
