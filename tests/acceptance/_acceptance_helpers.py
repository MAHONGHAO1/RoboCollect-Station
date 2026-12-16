"""Shared black-box helpers for the W0-W2 acceptance suite (public API only)."""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq

from robocollect.engine.session import EdgeSessionController

SMALL = {"fps": 30, "width": 160, "height": 120}
CAMERAS = ("observation.images.cam_top", "observation.images.cam_wrist")
STAGING = ".robocollect_staging"
QUARANTINE = ".robocollect_quarantine"


def make_controller(root: Path, **kwargs: Any) -> EdgeSessionController:
    params: dict[str, Any] = {**SMALL, **kwargs}
    return EdgeSessionController(output_dir=root, **params)


def record_episode(
    ctrl: EdgeSessionController,
    *,
    seconds: float = 0.35,
    task: str = "accept_task",
    preflight: bool = True,
) -> dict[str, Any]:
    if preflight:
        report = ctrl.run_preflight()
        assert report.passed, report.to_dict()
    ctrl.start_recording(task_prompt=task)
    time.sleep(seconds)
    return ctrl.stop_recording()


def parquet_rel(ep: int) -> str:
    return f"data/chunk-000/episode_{ep:06d}.parquet"


def video_rel(cam: str, ep: int) -> str:
    return f"videos/chunk-000/{cam}/episode_{ep:06d}.mp4"


def episode_rels(ep: int) -> list[str]:
    return [parquet_rel(ep), *(video_rel(cam, ep) for cam in CAMERAS)]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def tree_digest(root: Path, entries: tuple[str, ...] = ("data", "videos")) -> dict[str, str]:
    """Hash every file under the given top-level entries (files or folders)."""
    out: dict[str, str] = {}
    for entry in entries:
        base = root / entry
        if base.is_file():
            out[entry] = sha256(base)
        elif base.is_dir():
            for path in sorted(base.rglob("*")):
                if path.is_file():
                    out[path.relative_to(root).as_posix()] = sha256(path)
    return out


def committed_state_digest(root: Path) -> dict[str, str]:
    return tree_digest(root, ("data", "videos", "meta", "sha256sums.json"))


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def episodes(root: Path) -> list[dict[str, Any]]:
    return read_jsonl(root / "meta" / "episodes.jsonl")


def copy_dataset(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns(".robocollect.lock"))
    return dst


def rewrite_parquet(
    path: Path,
    mutate: Callable[[dict[str, list[Any]]], None] | None = None,
    **write_kwargs: Any,
) -> None:
    table = pq.read_table(path)
    cols = table.to_pydict()
    if mutate is not None:
        mutate(cols)
    pq.write_table(pa.Table.from_pydict(cols, schema=table.schema), path, **write_kwargs)


def reencode_video(path: Path, keep_frames: int, scratch: Path, fps: int = 30) -> None:
    """Re-encode the video keeping only its first ``keep_frames`` frames."""
    with av.open(str(path), mode="r") as src:
        frames = [f.to_ndarray(format="rgb24") for f in src.decode(video=0)][:keep_frames]
    scratch.mkdir(parents=True, exist_ok=True)
    tmp = scratch / "reencoded.mp4"
    with av.open(str(tmp), mode="w", format="mp4") as dst:
        try:
            stream = dst.add_stream("libx264", rate=fps)
        except Exception:
            stream = dst.add_stream("mpeg4", rate=fps)
        stream.width, stream.height, stream.pix_fmt = frames[0].shape[1], frames[0].shape[0], "yuv420p"
        for i, rgb in enumerate(frames):
            frame = av.VideoFrame.from_ndarray(np.ascontiguousarray(rgb), format="rgb24")
            frame.pts = i
            for pkt in stream.encode(frame):
                dst.mux(pkt)
        for pkt in stream.encode():
            dst.mux(pkt)
    shutil.move(str(tmp), str(path))


def quarantine_reports(root: Path) -> list[dict[str, Any]]:
    qroot = root / QUARANTINE
    if not qroot.is_dir():
        return []
    return [read_json(p) for p in sorted(qroot.glob("*/quarantine_report.json"))]


def incident_kinds(ctrl: EdgeSessionController) -> list[str]:
    return [str(item.get("kind")) for item in ctrl.snapshot()["incidents"]]
