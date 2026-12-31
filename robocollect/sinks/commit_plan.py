"""Crash-safe two-phase commit of a staged episode (sink-agnostic plan + executor).

A ``CommitPlan`` lists every file move (dataset-root-relative ``src -> dst``) plus the complete new
contents of every metadata file. Execution runs six named substeps:

``fsync_staging`` -> ``wal_committing`` -> ``move_files`` -> ``write_meta`` -> ``wal_committed`` ->
``cleanup``.

Once the ``committing`` WAL (which embeds the whole plan) is durable, recovery can finish the
commit without the writer by replaying ``roll_forward``; every step is idempotent.
"""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .durable_io import atomic_write_text, fsync_dir, fsync_file

COMMIT_STEPS = (
    "fsync_staging",
    "wal_committing",
    "move_files",
    "write_meta",
    "wal_committed",
    "cleanup",
)
CRASH_STEP_ENV = "ROBOCOLLECT_CRASH_AT_COMMIT_STEP"
CRASH_MOVES_ENV = "ROBOCOLLECT_CRASH_AFTER_MOVES"
WAL_NAME = "wal.json"
STAGING_DIR_NAME = ".robocollect_staging"
CRASH_EXIT_CODE = 137


@dataclass
class CommitPlan:
    """Everything needed to (re)apply one commit: moves, new meta contents, caller receipt."""

    moves: list[tuple[str, str]] = field(default_factory=list)
    meta_files: dict[str, str] = field(default_factory=dict)
    receipt: dict[str, Any] = field(default_factory=dict)

    def to_wal(self) -> dict[str, Any]:
        return {
            "moves": [[src, dst] for src, dst in self.moves],
            "meta_files": dict(self.meta_files),
            "receipt": dict(self.receipt),
        }

    @classmethod
    def from_wal(cls, wal: dict[str, Any]) -> CommitPlan:
        moves = [(str(src), str(dst)) for src, dst in wal["moves"]]
        meta = {str(k): str(v) for k, v in dict(wal["meta_files"]).items()}
        return cls(moves=moves, meta_files=meta, receipt=dict(wal.get("receipt") or {}))


class CrashHooks:
    """Test-only crash injection driven by environment variables (writer process only)."""

    def __init__(self, enabled: bool) -> None:
        self._step = os.environ.get(CRASH_STEP_ENV, "") if enabled else ""
        raw_moves = os.environ.get(CRASH_MOVES_ENV, "") if enabled else ""
        self._after_moves = int(raw_moves) if raw_moves.strip().isdigit() else 0

    def before(self, step: str) -> None:
        if self._step and self._step == step:
            os._exit(CRASH_EXIT_CODE)

    def after_move(self, moves_done: int) -> None:
        if self._after_moves and moves_done >= self._after_moves:
            os._exit(CRASH_EXIT_CODE)


def write_wal(staging_dir: Path, payload: dict[str, Any]) -> None:
    """Atomically and durably replace ``staging_dir/wal.json``."""
    atomic_write_text(staging_dir / WAL_NAME, json.dumps(payload, ensure_ascii=False) + "\n")


def _apply_moves(root: Path, moves: list[tuple[str, str]], hooks: CrashHooks) -> None:
    touched: set[Path] = set()
    for done, (src_rel, dst_rel) in enumerate(moves, start=1):
        src, dst = root / src_rel, root / dst_rel
        if src.is_file():
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.replace(src, dst)
            touched.update((src.parent, dst.parent))
        # src gone: already moved by an earlier (crashed) attempt -> idempotent no-op.
        hooks.after_move(done)
    for folder in touched:
        fsync_dir(folder)


def roll_forward(
    root: Path,
    staging_dir: Path,
    plan: CommitPlan,
    wal_base: dict[str, Any],
    hooks: CrashHooks | None = None,
) -> None:
    """Finish a commit whose ``committing`` WAL is durable (writer or recovery; idempotent)."""
    hooks = hooks or CrashHooks(enabled=False)
    hooks.before("move_files")
    _apply_moves(root, plan.moves, hooks)
    hooks.before("write_meta")
    for rel, text in plan.meta_files.items():
        atomic_write_text(root / rel, text)
    hooks.before("wal_committed")
    write_wal(staging_dir, {**wal_base, "status": "committed", "receipt": plan.receipt})
    hooks.before("cleanup")
    shutil.rmtree(staging_dir, ignore_errors=True)
    fsync_dir(staging_dir.parent)


def run_commit(
    root: Path,
    staging_dir: Path,
    plan: CommitPlan,
    *,
    wal_base: dict[str, Any] | None = None,
    crash_hooks: bool = False,
) -> dict[str, Any]:
    """Execute all six commit substeps in order; returns the plan's receipt."""
    hooks = CrashHooks(enabled=crash_hooks)
    base = dict(wal_base or {})
    hooks.before("fsync_staging")
    for src_rel, _ in plan.moves:
        fsync_file(root / src_rel)
    fsync_dir(staging_dir)
    hooks.before("wal_committing")
    write_wal(staging_dir, {**base, "status": "committing", **plan.to_wal()})
    roll_forward(root, staging_dir, plan, base, hooks)
    return plan.receipt


def recover_committing_run(root: Path, staging_dir: Path, wal: dict[str, Any]) -> str | None:
    """Recovery entry: roll a ``committing`` run forward, clean a ``committed`` one.

    Returns ``"rolled_forward"`` / ``"cleaned"``, or None when the run never reached
    ``committing`` (caller quarantines it).
    """
    status = wal.get("status")
    if status == "committed":
        shutil.rmtree(staging_dir, ignore_errors=True)
        return "cleaned"
    if status != "committing":
        return None
    plan = CommitPlan.from_wal(wal)
    base = {k: v for k, v in wal.items() if k not in ("moves", "meta_files", "receipt", "status")}
    roll_forward(root, staging_dir, plan, base)
    return "rolled_forward"
