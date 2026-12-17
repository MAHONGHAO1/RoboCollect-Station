"""LeRobot v2.1 start-up consistency sweep: move unreferenced data/video files out of the way."""

from __future__ import annotations

import os
from pathlib import Path

from .durable_io import atomic_write_text, fsync_dir
from .lerobot_v21_commit import EPISODES_REL, MANIFEST_NAME, load_manifest, manifest_text
from .lerobot_v21_meta import (
    CHUNKS_SIZE,
    DATA_PATH_TEMPLATE,
    VIDEO_PATH_TEMPLATE,
    declared_cameras,
    read_info,
    read_jsonl,
)

CONTENT_DIRS = ("data", "videos")


def _referenced_files(root: Path) -> set[str] | None:
    """Files episodes.jsonl references, or None when metadata is too broken to judge safely."""
    try:
        episodes = read_jsonl(root / EPISODES_REL)
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    info = read_info(root)
    if not info:
        return None if episodes else set()
    size = info.get("chunks_size", CHUNKS_SIZE)
    size = size if isinstance(size, int) and size > 0 else CHUNKS_SIZE
    data_tpl = str(info.get("data_path") or DATA_PATH_TEMPLATE)
    video_tpl = str(info.get("video_path") or VIDEO_PATH_TEMPLATE)
    cameras = declared_cameras(info)
    refs: set[str] = set()
    for row in episodes:
        ep = row.get("episode_index")
        if not isinstance(ep, int):
            continue
        chunk = ep // size
        refs.add(data_tpl.format(episode_chunk=chunk, episode_index=ep))
        for cam in cameras:
            refs.add(video_tpl.format(episode_chunk=chunk, video_key=cam, episode_index=ep))
    return refs


def find_unreferenced(root: Path) -> list[str]:
    refs = _referenced_files(root)
    if refs is None:
        return []
    out: list[str] = []
    for folder in CONTENT_DIRS:
        base = root / folder
        if base.is_dir():
            for path in sorted(base.rglob("*")):
                rel = path.relative_to(root).as_posix()
                if path.is_file() and rel not in refs:
                    out.append(rel)
    return out


def sweep_unreferenced(root: Path, dest_dir: Path) -> list[str]:
    """Move every unreferenced data/video file under ``dest_dir`` (keeping its relative path).

    Manifest entries of swept files are dropped so the committed state stays verify-clean.
    Caller holds the dataset lock and has already rolled forward any pending commit.
    """
    orphans = find_unreferenced(root)
    for rel in orphans:
        target = dest_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        os.replace(root / rel, target)
        fsync_dir(target.parent)
    if orphans and (root / MANIFEST_NAME).is_file():
        manifest = load_manifest(root)
        if any(rel in manifest for rel in orphans):
            kept = {k: v for k, v in manifest.items() if k not in set(orphans)}
            atomic_write_text(root / MANIFEST_NAME, manifest_text(kept))
    return orphans
