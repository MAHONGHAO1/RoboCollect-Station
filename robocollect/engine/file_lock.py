"""Cross-platform advisory file lock (Windows msvcrt / POSIX fcntl)."""

from __future__ import annotations

import contextlib
import sys
import time
from collections.abc import Iterator
from pathlib import Path

from .paths import SessionPaths


def _acquire_os_lock(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _release_os_lock(fd: int) -> None:
    if sys.platform == "win32":
        import msvcrt

        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)


@contextlib.contextmanager
def dataset_lock(dataset_root: Path, *, timeout_s: float = 10.0) -> Iterator[None]:
    """Acquire an exclusive per-dataset filesystem lock without Unix-only fcntl on Windows."""
    paths = SessionPaths.from_raw(dataset_root)
    paths.ensure_root()
    lock_path = paths.lock_file
    handle = lock_path.open("a+b")
    if handle.tell() == 0:
        handle.write(b"0")
        handle.flush()
    deadline = time.monotonic() + timeout_s
    acquired = False
    try:
        while True:
            try:
                handle.seek(0)
                _acquire_os_lock(handle.fileno())
                acquired = True
                break
            except OSError as exc:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Timed out acquiring lock {lock_path}") from exc
                time.sleep(0.02)
        yield
    finally:
        if acquired:
            with contextlib.suppress(OSError):
                handle.seek(0)
                _release_os_lock(handle.fileno())
        handle.close()
