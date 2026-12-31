"""Read-only format detection and episode loaders for LeRobot v2.1, v3.0, and HDF5."""

from __future__ import annotations

import importlib.util
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq

from ..qc.checks_vision import sample_video_frames
from ..qc.types import EpisodeSample
from .stability import FileStabilityTracker
from .v3_meta import load_v30_episode_meta


@dataclass(frozen=True)
class EpisodeRef:
    """Immutable descriptor of one ready-to-scan episode on disk (read-only)."""

    episode_index: int
    fmt: str
    data_path: Path
    video_paths: dict[str, Path] = field(default_factory=dict)
    video_time_ranges: dict[str, tuple[float, float]] = field(default_factory=dict)
    task: str = "default_task"
    fps: int = 30
    joint_names: tuple[str, ...] = ()
    robot_type: str = ""
    sync_audit: dict[str, Any] | None = None


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    out: list[dict[str, Any]] = []
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                obj = json.loads(line)
                if isinstance(obj, dict):
                    out.append(obj)
    except (OSError, ValueError):
        return out
    return out


def detect_watch_format(root: Path) -> str:
    """Detect whether ``root`` is LeRobot v3.0, LeRobot v2.1, or per-episode HDF5."""
    if not root.is_dir():
        return "unknown"
    info = _read_json(root / "meta" / "info.json")
    if info:
        ver = str(info.get("codebase_version", "")).lower()
        if ver.startswith("v3") or (root / "meta" / "episodes").is_dir():
            return "lerobot_v30"
        return "lerobot_v21"
    if any(root.glob("*.hdf5")) or any(root.glob("*.h5")):
        return "hdf5_per_episode"
    return "unknown"


def _extract_meta_specs(info: dict[str, Any]) -> tuple[int, str, tuple[str, ...], list[str]]:
    fps = int(info.get("fps", 30) or 30)
    robot_type = str(info.get("robot_type", "") or "")
    raw_feats = info.get("features")
    features: dict[str, Any] = raw_feats if isinstance(raw_feats, dict) else {}
    state_feat = features.get("observation.state")
    raw_names = state_feat.get("names", []) if isinstance(state_feat, dict) else []
    joint_names = tuple(str(x) for x in raw_names) if isinstance(raw_names, list) else ()
    cam_keys = [
        k for k, v in features.items()
        if isinstance(v, dict) and v.get("dtype") in ("video", "image")
    ]
    return fps, robot_type, joint_names, cam_keys


def _discover_v21(
    root: Path, stability: FileStabilityTracker
) -> tuple[list[EpisodeRef], str]:
    info = _read_json(root / "meta" / "info.json")
    fps, robot_type, joint_names, cam_keys = _extract_meta_specs(info)
    ep_rows = _read_jsonl(root / "meta" / "episodes.jsonl")
    sync_map = {
        int(r["episode_index"]): r
        for r in _read_jsonl(root / "meta" / "sync_audit.jsonl")
        if "episode_index" in r
    }
    task_by_ep = {
        int(r["episode_index"]): str((r.get("tasks") or ["default_task"])[0])
        for r in ep_rows
        if "episode_index" in r
    }
    refs: list[EpisodeRef] = []
    status = "watching"
    data_dir = root / "data"
    pq_paths = sorted(data_dir.rglob("episode_*.parquet")) if data_dir.is_dir() else []
    for pq_path in pq_paths:
        stem = pq_path.stem.removeprefix("episode_")
        if not stem.isdigit():
            continue
        ep_idx = int(stem)
        chunk = pq_path.parent.name
        vids: dict[str, Path] = {}
        req_files = [pq_path]
        for cam in cam_keys:
            vp = root / "videos" / chunk / cam / f"episode_{ep_idx:06d}.mp4"
            if vp.is_file():
                vids[cam] = vp
                req_files.append(vp)
        ok, st = stability.check_all(req_files)
        if not ok:
            status = st if st == "awaiting_flush" else status
            continue
        refs.append(
            EpisodeRef(
                episode_index=ep_idx, fmt="lerobot_v21", data_path=pq_path,
                video_paths=vids, task=task_by_ep.get(ep_idx, "default_task"),
                fps=fps, joint_names=joint_names, robot_type=robot_type,
                sync_audit=sync_map.get(ep_idx),
            )
        )
    return refs, status


def _discover_v30(
    root: Path, stability: FileStabilityTracker
) -> tuple[list[EpisodeRef], str]:
    info = _read_json(root / "meta" / "info.json")
    fps, robot_type, joint_names, cam_keys = _extract_meta_specs(info)
    v3_meta = load_v30_episode_meta(root, cam_keys)
    data_files = sorted((root / "data").rglob("*.parquet")) if (root / "data").is_dir() else []
    refs: list[EpisodeRef] = []
    status = "watching"
    seen_eps: set[int] = set()
    for pq_path in data_files:
        ok, st = stability.check(pq_path)
        if not ok:
            status = st
            continue
        try:
            tbl = pq.read_table(pq_path, columns=["episode_index"])
            ep_ids = sorted({int(v) for v in tbl.column("episode_index").to_pylist()})
        except Exception:
            status = "awaiting_flush"
            continue
        chunk = pq_path.parent.name
        for ep_idx in ep_ids:
            if ep_idx in seen_eps:
                continue
            seen_eps.add(ep_idx)
            meta_ep = v3_meta.get(ep_idx)
            vids: dict[str, Path] = dict(meta_ep.video_paths) if meta_ep else {}
            if not vids:
                for cam in cam_keys:
                    vp = root / "videos" / cam / chunk / f"{pq_path.stem}.mp4"
                    if vp.is_file():
                        vids[cam] = vp
            refs.append(
                EpisodeRef(
                    episode_index=ep_idx,
                    fmt="lerobot_v30",
                    data_path=pq_path,
                    video_paths=vids,
                    video_time_ranges=dict(meta_ep.video_ranges) if meta_ep else {},
                    task=meta_ep.task if meta_ep else "v3_task",
                    fps=fps,
                    joint_names=joint_names,
                    robot_type=robot_type,
                )
            )
    return refs, status


def _discover_hdf5(
    root: Path, stability: FileStabilityTracker
) -> tuple[list[EpisodeRef], str]:
    files = sorted([*root.glob("*.hdf5"), *root.glob("*.h5")])
    if importlib.util.find_spec("h5py") is None:
        return [], "missing_h5py_extra"
    refs: list[EpisodeRef] = []
    status = "watching"
    for idx, fp in enumerate(files):
        ok, st = stability.check(fp)
        if not ok:
            status = st
            continue
        refs.append(
            EpisodeRef(
                episode_index=idx, fmt="hdf5_per_episode", data_path=fp,
                task=fp.stem, fps=30,
            )
        )
    return refs, status


def discover_episodes(
    root: Path, fmt: str, stability: FileStabilityTracker
) -> tuple[list[EpisodeRef], str]:
    """Return all stable, readable episodes currently visible inside ``root``."""
    if fmt == "lerobot_v21":
        return _discover_v21(root, stability)
    if fmt == "lerobot_v30":
        return _discover_v30(root, stability)
    if fmt == "hdf5_per_episode":
        return _discover_hdf5(root, stability)
    return [], "watching"


def _load_parquet_episode(ref: EpisodeRef) -> EpisodeSample:
    tbl = pq.read_table(ref.data_path)
    if "episode_index" in tbl.column_names:
        ep_col = np.asarray(tbl.column("episode_index").to_pylist(), dtype=np.int64)
        mask = ep_col == ref.episode_index
        rows = np.flatnonzero(mask)
    else:
        rows = np.arange(tbl.num_rows, dtype=np.int64)

    def _col_arr(name: str, fallback_dim: int = 0) -> np.ndarray:
        if name not in tbl.column_names:
            if fallback_dim:
                return np.zeros((rows.size, fallback_dim), dtype=np.float32)
            return np.zeros(rows.size, dtype=np.float32)
        raw = tbl.column(name).to_pylist()
        sel = [raw[int(i)] for i in rows]
        return np.asarray(sel, dtype=np.float32)

    state = _col_arr("observation.state")
    if state.ndim == 1:
        state = state[:, None]
    action = _col_arr("action", state.shape[1])
    if action.ndim == 1:
        action = action[:, None]
    ts = _col_arr("timestamp")
    if ts.size == 0 or float(np.ptp(ts)) == 0.0:
        ts = np.arange(state.shape[0], dtype=np.float64) / float(max(1, ref.fps))
    else:
        ts = ts.astype(np.float64) - float(ts[0])

    frames: dict[str, list[np.ndarray]] = {}
    for cam, vp in ref.video_paths.items():
        win = ref.video_time_ranges.get(cam)
        frames[cam] = sample_video_frames(
            vp, max_frames=10, start_s=win[0] if win else None, end_s=win[1] if win else None
        )
    return EpisodeSample(
        episode_index=ref.episode_index, task=ref.task, fps=ref.fps,
        timestamps_s=ts, state=state, action=action, joint_names=ref.joint_names,
        sampled_frames=frames, camera_keys=tuple(ref.video_paths.keys()),
        sync_audit=ref.sync_audit, source_path=str(ref.data_path), robot_type=ref.robot_type,
    )


def _load_hdf5_episode(ref: EpisodeRef) -> EpisodeSample:
    import h5py

    with h5py.File(str(ref.data_path), "r") as fh:
        state = np.asarray(
            fh["observations/qpos"][:] if "observations/qpos" in fh else fh["state"][:],
            dtype=np.float32,
        )
        action = np.asarray(fh["action"][:], dtype=np.float32) if "action" in fh else state.copy()
        frames: dict[str, list[np.ndarray]] = {}
        if "observations/images" in fh:
            for cam in fh["observations/images"]:
                ds = fh["observations/images"][cam]
                n = int(ds.shape[0])
                pick = np.unique(np.linspace(0, max(0, n - 1), min(10, n)).round().astype(int))
                cam_imgs = [np.asarray(ds[int(i)], dtype=np.uint8) for i in pick]
                frames[f"observation.images.{cam}"] = cam_imgs
    ts = np.arange(state.shape[0], dtype=np.float64) / float(max(1, ref.fps))
    return EpisodeSample(
        episode_index=ref.episode_index, task=ref.task, fps=ref.fps,
        timestamps_s=ts, state=state, action=action, sampled_frames=frames,
        camera_keys=tuple(frames.keys()), source_path=str(ref.data_path),
    )


def load_episode_sample(ref: EpisodeRef) -> EpisodeSample:
    """Load one ready episode purely read-only into an ``EpisodeSample``."""
    if ref.fmt == "hdf5_per_episode":
        return _load_hdf5_episode(ref)
    return _load_parquet_episode(ref)
