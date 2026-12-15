"""Cross-platform advisory file lock (Windows msvcrt / POSIX fcntl)."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
import sys
import time
from typing import Iterator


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


@contextmanager
def dataset_lock(dataset_root: Path, *, timeout_s: float = 10.0) -> Iterator[None]:
    """Acquire an exclusive per-dataset filesystem lock without using Unix-only fcntl on Windows."""
    root = Path(dataset_root)
    root.mkdir(parents=True, exist_ok=True)
    lock_path = root / ".robocollect.lock"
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
            try:
                handle.seek(0)
                _release_os_lock(handle.fileno())
            except OSError:
                pass
        handle.close()
