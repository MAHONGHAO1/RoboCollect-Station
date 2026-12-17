"""LeRobot v2.1 commit planning: episode commit, discard and incremental SHA-256 manifest.

Plans are pure descriptions (moves + full new meta contents) executed by ``commit_plan``.
The manifest is updated incrementally: only the new episode's files and the rewritten meta
files are hashed; existing episode data/video entries are carried over untouched.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .commit_plan import CommitPlan
from .durable_io import sha256_bytes, sha256_file
from .lerobot_v21_meta import (
    build_info_json,
    declared_cameras,
    ensure_task_index,
    episode_parquet_rel,
    episode_video_rel,
    read_info,
    read_jsonl,
)
from .protocol import SinkJobConfig

MANIFEST_NAME = "sha256sums.json"
EPISODES_REL = "meta/episodes.jsonl"
STATS_REL = "meta/episodes_stats.jsonl"
SYNC_AUDIT_REL = "meta/sync_audit.jsonl"


def jsonl_text(rows: list[dict[str, Any]]) -> str:
    lines = [json.dumps(row, ensure_ascii=False) for row in rows]
    return ("\n".join(lines) + "\n") if lines else ""


def json_text(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


def manifest_text(manifest: dict[str, str]) -> str:
    return json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def _scan_manifest(root: Path) -> dict[str, str]:
    """Bootstrap for legacy datasets lacking a readable manifest (one-off full hash)."""
    manifest: dict[str, str] = {}
    for folder in ("meta", "data", "videos"):
        base = root / folder
        if base.is_dir():
            for path in sorted(base.rglob("*")):
                if path.is_file() and ".tmp" not in path.name:
                    manifest[path.relative_to(root).as_posix()] = sha256_file(path)
    return manifest


def load_manifest(root: Path) -> dict[str, str]:
    path = root / MANIFEST_NAME
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            data = None
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items()}
    return _scan_manifest(root)


def _seal_manifest(meta: dict[str, str], manifest: dict[str, str]) -> None:
    """Hash every rewritten meta file from its new contents and add sha256sums.json last."""
    for rel, text in meta.items():
        manifest[rel] = sha256_bytes(text.encode("utf-8"))
    meta[MANIFEST_NAME] = manifest_text(manifest)


def _root_rel(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return str(path)


def _sidecar_meta(root: Path, ep_idx: int, sidecars: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    calibration = sidecars.get("calibration")
    if calibration:
        out["meta/calibration.json"] = json_text(calibration)
    audit = sidecars.get("sync_audit")
    if audit:
        rows = read_jsonl(root / SYNC_AUDIT_REL)
        rows = [r for r in rows if int(r.get("episode_index", -1)) != ep_idx]
        rows.append(dict(audit))
        rows.sort(key=lambda r: int(r.get("episode_index", 0)))
        out[SYNC_AUDIT_REL] = jsonl_text(rows)
    return out


def plan_episode_commit(
    root: Path, staging_dir: Path, job: SinkJobConfig, payload: dict[str, Any]
) -> CommitPlan:
    """Plan promotion of one staged episode (caller holds the dataset lock)."""
    ep_idx = job.allocation.episode_index
    episodes = read_jsonl(root / EPISODES_REL)
    if ep_idx != len(episodes):
        raise ValueError(f"Stale allocation: episode {ep_idx} but dataset has {len(episodes)}")
    data_rel = episode_parquet_rel(ep_idx)
    moves = [(_root_rel(root, staging_dir / "episode.parquet"), data_rel)]
    videos: dict[str, str] = {}
    for cam in job.adapter_info.cameras:
        videos[cam.key] = episode_video_rel(cam.key, ep_idx)
        moves.append((_root_rel(root, staging_dir / f"{cam.key}.mp4"), videos[cam.key]))

    task = job.task_prompt.strip() or "default_task"
    _, tasks = ensure_task_index(root, task)
    stats = read_jsonl(root / STATS_REL)
    frame_count = int(payload["frame_count"])
    episodes.append({"episode_index": ep_idx, "tasks": [task], "length": frame_count})
    stats.append(payload["episode_stats"])
    total_frames = sum(int(item["length"]) for item in episodes)
    info = build_info_json(
        adapter_info=job.adapter_info,
        total_episodes=len(episodes),
        total_frames=total_frames,
        total_tasks=len(tasks),
        video_codec=str(payload.get("video_codec", "h264")),
    )
    meta = {
        "meta/tasks.jsonl": jsonl_text(tasks),
        EPISODES_REL: jsonl_text(episodes),
        STATS_REL: jsonl_text(stats),
        "meta/info.json": json_text(info),
    }
    meta.update(_sidecar_meta(root, ep_idx, dict(payload.get("sidecars") or {})))
    manifest = load_manifest(root)
    for src, dst in moves:
        manifest[dst] = sha256_file(root / src)
    _seal_manifest(meta, manifest)
    receipt = {
        "episode_index": ep_idx,
        "length": frame_count,
        "task": task,
        "data_path": data_rel,
        "video_paths": videos,
        "total_episodes": len(episodes),
        "total_frames": total_frames,
        "manifest_files": len(manifest),
    }
    return CommitPlan(moves=moves, meta_files=meta, receipt=receipt)


def plan_discard_last(root: Path, staging_dir: Path) -> CommitPlan | None:
    """Plan removal of the newest episode: its files move into staging, meta is rewritten."""
    episodes = read_jsonl(root / EPISODES_REL)
    if not episodes:
        return None
    ep_idx = int(episodes.pop()["episode_index"])
    info = read_info(root)
    cameras = declared_cameras(info)
    removed = [episode_parquet_rel(ep_idx), *(episode_video_rel(c, ep_idx) for c in cameras)]
    moves = [
        (rel, _root_rel(root, staging_dir / f"{i}_{Path(rel).name}"))
        for i, rel in enumerate(removed)
        if (root / rel).is_file()
    ]
    keep = [r for r in read_jsonl(root / STATS_REL) if int(r.get("episode_index", -1)) != ep_idx]
    meta = {EPISODES_REL: jsonl_text(episodes), STATS_REL: jsonl_text(keep)}
    if (root / SYNC_AUDIT_REL).is_file():
        rows = read_jsonl(root / SYNC_AUDIT_REL)
        meta[SYNC_AUDIT_REL] = jsonl_text(
            [r for r in rows if int(r.get("episode_index", -1)) != ep_idx]
        )
    if info:
        info["total_episodes"] = len(episodes)
        info["total_frames"] = sum(int(e["length"]) for e in episodes)
        info["total_videos"] = len(episodes) * len(cameras)
        info["splits"] = {"train": f"0:{len(episodes)}"}
        meta["meta/info.json"] = json_text(info)
    manifest = {k: v for k, v in load_manifest(root).items() if k not in set(removed)}
    _seal_manifest(meta, manifest)
    receipt = {"discarded": True, "episode_index": ep_idx, "remaining_episodes": len(episodes)}
    return CommitPlan(moves=moves, meta_files=meta, receipt=receipt)
