"""Atomic persistence of LeRobot calibration & time-sync audit sidecars."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .file_lock import dataset_lock


def _atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        raw = line.strip()
        if raw:
            rows.append(json.loads(raw))
    return rows


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def _refresh_sha256_manifest(dataset_root: Path) -> None:
    manifest_path = dataset_root / "sha256sums.json"
    if not manifest_path.is_file():
        return
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for rel in ("meta/calibration.json", "meta/sync_audit.jsonl"):
        fp = dataset_root / rel
        if fp.is_file():
            manifest[rel] = _sha256_file(fp)
    _atomic_write(manifest_path, json.dumps(manifest, indent=2, sort_keys=True) + "\n")


def persist_episode_sidecars(
    dataset_root: Path,
    *,
    episode_index: int,
    calibration: dict[str, Any] | None,
    sync_audit: dict[str, Any] | None,
) -> None:
    """Persist meta/calibration.json and meta/sync_audit.jsonl under dataset_lock."""
    meta_dir = dataset_root / "meta"
    if not meta_dir.is_dir():
        return
    with dataset_lock(dataset_root):
        if calibration:
            cal_path = meta_dir / "calibration.json"
            _atomic_write(cal_path, json.dumps(calibration, indent=2, ensure_ascii=False) + "\n")
        if sync_audit:
            audit_path = meta_dir / "sync_audit.jsonl"
            rows = [
                r
                for r in _read_jsonl(audit_path)
                if int(r.get("episode_index", -1)) != episode_index
            ]
            rows.append(sync_audit)
            rows.sort(key=lambda r: int(r.get("episode_index", 0)))
            text = "\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n"
            _atomic_write(audit_path, text)
        _refresh_sha256_manifest(dataset_root)
