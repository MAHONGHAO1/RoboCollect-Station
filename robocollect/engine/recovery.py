"""Crash recovery & orphan staging quarantine to guarantee zero dataset corruption."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
from typing import Any

from .file_lock import dataset_lock

STAGING_DIR_NAME = ".robocollect_staging"
QUARANTINE_DIR_NAME = ".robocollect_quarantine"


def list_quarantined_runs(dataset_root: Path) -> list[dict[str, Any]]:
    """Read-only list of previously quarantined crashed runs."""
    qroot = Path(dataset_root) / QUARANTINE_DIR_NAME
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
    sroot = Path(dataset_root) / STAGING_DIR_NAME
    if not sroot.is_dir():
        return []
    return sorted(p.name for p in sroot.iterdir() if p.is_dir())


def recover_orphan_staging(
    dataset_root: Path,
    *,
    reason: str = "crash_recovery",
) -> dict[str, Any]:
    """Move all uncommitted staging runs into quarantine with structured audit reports."""
    root = Path(dataset_root)
    sroot = root / STAGING_DIR_NAME
    qroot = root / QUARANTINE_DIR_NAME
    recovered: list[dict[str, Any]] = []

    with dataset_lock(root):
        if not sroot.is_dir():
            return {"recovered_count": 0, "runs": [], "dataset_clean": True}
        qroot.mkdir(parents=True, exist_ok=True)
        for staging_run in sorted(sroot.iterdir()):
            if not staging_run.is_dir():
                continue
            wal_path = staging_run / "wal.json"
            wal_data: dict[str, Any] = {}
            if wal_path.is_file():
                try:
                    wal_data = json.loads(wal_path.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    wal_data = {"raw_wal_corrupt": True}

            dest = qroot / staging_run.name
            if dest.exists():
                dest = qroot / f"{staging_run.name}_{int(datetime.now(timezone.utc).timestamp())}"
            shutil.move(str(staging_run), str(dest))

            files = sorted(
                p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file()
            )
            report = {
                "run_id": staging_run.name,
                "quarantined_at_iso": datetime.now(timezone.utc).isoformat(),
                "reason": reason,
                "wal": wal_data,
                "files_preserved": files,
            }
            (dest / "quarantine_report.json").write_text(
                json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            recovered.append(report)

    return {
        "recovered_count": len(recovered),
        "runs": recovered,
        "dataset_clean": True,
    }
