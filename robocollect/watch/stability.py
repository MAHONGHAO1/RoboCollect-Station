"""Two-stage file stability and readability guard preventing partial-read crashes."""

from __future__ import annotations

import importlib.util
import time
from dataclasses import dataclass
from pathlib import Path

import av
import pyarrow.parquet as pq


@dataclass
class _SeenFile:
    size: int
    mtime_ns: int
    stable_since: float


def _probe_readable(path: Path) -> bool:
    suffix = path.suffix.lower()
    try:
        if suffix == ".parquet":
            pf = pq.ParquetFile(path)
            _ = pf.metadata.num_rows
            return True
        if suffix in (".mp4", ".mkv", ".mov"):
            with av.open(str(path)) as container:
                return bool(container.streams.video)
        if suffix in (".hdf5", ".h5"):
            if importlib.util.find_spec("h5py") is None:
                return True
            import h5py

            with h5py.File(str(path), "r") as fh:
                _ = list(fh.keys())
            return True
        return path.is_file() and path.stat().st_size > 0
    except Exception:
        return False


class FileStabilityTracker:
    """Requires quiet size/mtime AND container header/footer readability before QC runs."""

    def __init__(self, *, stable_ms: float = 400.0) -> None:
        self._stable_s = max(0.0, float(stable_ms) / 1000.0)
        self._seen: dict[str, _SeenFile] = {}

    def check(self, path: Path, *, now: float | None = None) -> tuple[bool, str]:
        """Return ``(ready, status)`` where status is ready/settling/awaiting_flush/missing."""
        if not path.is_file():
            return False, "missing"
        try:
            st = path.stat()
        except OSError:
            return False, "missing"
        if st.st_size == 0:
            return False, "settling"

        ts = time.monotonic() if now is None else now
        key = str(path.resolve())
        prev = self._seen.get(key)
        if prev is None or prev.size != st.st_size or prev.mtime_ns != st.st_mtime_ns:
            self._seen[key] = _SeenFile(st.st_size, st.st_mtime_ns, ts)
            if self._stable_s > 0.0:
                return False, "settling"
        elif ts - prev.stable_since < self._stable_s:
            return False, "settling"

        if not _probe_readable(path):
            return False, "awaiting_flush"
        return True, "ready"

    def check_all(self, paths: list[Path], *, now: float | None = None) -> tuple[bool, str]:
        """Return ready only when every required file for an episode is stable and readable."""
        if not paths:
            return False, "missing"
        ts = time.monotonic() if now is None else now
        worst = "ready"
        for p in paths:
            ok, status = self.check(p, now=ts)
            if not ok:
                if status == "awaiting_flush":
                    return False, "awaiting_flush"
                worst = status
        return worst == "ready", worst
