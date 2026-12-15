"""Single-source filesystem path value object shared by parent and spawned subprocesses."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

STAGING_DIR_NAME = ".robocollect_staging"
QUARANTINE_DIR_NAME = ".robocollect_quarantine"
LOCK_FILE_NAME = ".robocollect.lock"


@dataclass(frozen=True)
class SessionPaths:
    """Immutable resolved directory layout eliminating parent/subprocess path drift."""

    root: Path

    @classmethod
    def from_raw(cls, raw: Path | str) -> SessionPaths:
        return cls(root=Path(raw).expanduser().resolve())

    @property
    def staging_root(self) -> Path:
        return self.root / STAGING_DIR_NAME

    @property
    def quarantine_root(self) -> Path:
        return self.root / QUARANTINE_DIR_NAME

    @property
    def lock_file(self) -> Path:
        return self.root / LOCK_FILE_NAME

    def run_staging_dir(self, run_id: str) -> Path:
        return self.staging_root / run_id

    def ensure_root(self) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        return self.root
