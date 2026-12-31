"""Filesystem invariants: orphan files, SHA-256 manifest consistency, and staging leftovers."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from .layout import CONTENT_DIRS, MANIFEST_NAME, STAGING_DIR_NAME
from .report import VerifyReport


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_staging_leftover(root: Path, report: VerifyReport) -> None:
    staging = root / STAGING_DIR_NAME
    if not staging.is_dir():
        return
    leftovers = sorted(p.name for p in staging.iterdir())
    if leftovers:
        report.add("staging_leftover", f"{STAGING_DIR_NAME}/ contains {leftovers[:10]}")


def check_orphans(root: Path, referenced: dict[str, int], report: VerifyReport) -> None:
    """Flag every file under data/ or videos/ that episodes.jsonl does not reference."""
    for folder in CONTENT_DIRS:
        base = root / folder
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(root).as_posix()
            if rel not in referenced:
                report.add("orphan_file", f"{rel} is not referenced by episodes.jsonl")


def _load_manifest(root: Path, report: VerifyReport) -> dict[str, str] | None:
    path = root / MANIFEST_NAME
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        report.add("hash_mismatch", f"{MANIFEST_NAME} unreadable: {exc}")
        return None
    if not isinstance(data, dict):
        report.add("hash_mismatch", f"{MANIFEST_NAME} is not a JSON object")
        return None
    return {str(k): str(v) for k, v in data.items()}


def _check_entry(root: Path, rel: str, digest: str, ep: int | None, report: VerifyReport) -> None:
    path = root / rel
    if not path.is_file():
        report.add("hash_mismatch", f"{rel} listed in {MANIFEST_NAME} but missing", ep)
    elif sha256_file(path) != digest:
        report.add("hash_mismatch", f"{rel} content differs from {MANIFEST_NAME}", ep)


def check_manifest(root: Path, referenced: dict[str, int], report: VerifyReport) -> None:
    """Every manifest entry must match file bytes; every referenced file must be listed."""
    if not (root / MANIFEST_NAME).is_file():
        if referenced:
            report.add("hash_mismatch", f"{MANIFEST_NAME} missing for a non-empty dataset")
        return
    manifest = _load_manifest(root, report)
    if manifest is None:
        return
    for rel, digest in sorted(manifest.items()):
        _check_entry(root, rel, digest, referenced.get(rel), report)
    for rel, ep in sorted(referenced.items()):
        if rel not in manifest:
            report.add("hash_mismatch", f"{rel} absent from {MANIFEST_NAME}", ep)
