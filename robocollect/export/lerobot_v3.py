"""Validated LeRobotDataset v3.0 exporter with verify gate and optional QC/fill filtering."""

from __future__ import annotations

import importlib.util
import json
import shutil
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from ..qc.runner import load_qc_ledger
from ..verify import verify_dataset
from .v3_writer import concat_videos_to_v3, write_v3_meta_files

_DEFAULT_DATA_TPL = "data/chunk-{episode_chunk:03d}/episode_{episode_index:06d}.parquet"
_DEFAULT_VIDEO_TPL = (
    "videos/chunk-{episode_chunk:03d}/{video_key}/episode_{episode_index:06d}.mp4"
)


@dataclass
class ExportV3Report:
    """Structured result of `robocollect export --v3`."""

    ok: bool
    source_dir: str
    output_dir: str
    episodes_exported: int = 0
    episodes_skipped: int = 0
    total_frames: int = 0
    official_loader_checked: bool = False
    official_loader_passed: bool = False
    error: str = ""
    skipped_indices: list[int] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "source_dir": self.source_dir,
            "output_dir": self.output_dir,
            "episodes_exported": self.episodes_exported,
            "episodes_skipped": self.episodes_skipped,
            "total_frames": self.total_frames,
            "official_loader_checked": self.official_loader_checked,
            "official_loader_passed": self.official_loader_passed,
            "error": self.error,
            "skipped_indices": list(self.skipped_indices),
        }


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _filter_excluded_indices(
    src_dir: Path, *, exclude_red: bool, exclude_filled: bool
) -> set[int]:
    excluded: set[int] = set()
    if exclude_red:
        for row in load_qc_ledger(src_dir / ".robocollect_qc" / "qc_ledger.jsonl", limit=10000):
            if row.get("light") == "red" and "episode_index" in row:
                excluded.add(int(row["episode_index"]))
    if exclude_filled:
        for row in _read_jsonl(src_dir / "meta" / "sync_audit.jsonl"):
            if "episode_index" not in row:
                continue
            raw_filled = row.get("filled_frames")
            has_filled = (
                len(raw_filled) > 0
                if isinstance(raw_filled, list)
                else bool(raw_filled and int(raw_filled) > 0)
            )
            has_dropped = int(row.get("dropped_frames", 0) or 0) > 0
            if has_filled or has_dropped:
                excluded.add(int(row["episode_index"]))
    return excluded


def _build_v3_parquet_and_meta(
    src_dir: Path,
    out_dir: Path,
    info: dict[str, Any],
    kept_rows: list[dict[str, Any]],
) -> int:
    fps = int(info.get("fps", 30))
    chunks_size = int(info.get("chunks_size", 1000) or 1000)
    data_tpl = str(info.get("data_path", _DEFAULT_DATA_TPL))
    video_tpl = str(info.get("video_path", _DEFAULT_VIDEO_TPL))
    raw_features = info.get("features")
    features: dict[str, Any] = raw_features if isinstance(raw_features, dict) else {}
    cam_keys = [
        k for k, v in features.items() if isinstance(v, dict) and v.get("dtype") == "video"
    ]

    all_tables: list[pa.Table] = []
    ep_meta_rows: list[dict[str, Any]] = []
    task_to_idx: dict[str, int] = {}
    global_idx = 0

    src_vids_by_cam: dict[str, list[Path]] = {c: [] for c in cam_keys}
    for new_ep_idx, row in enumerate(kept_rows):
        old_ep = int(row["episode_index"])
        chunk = old_ep // chunks_size
        pq_path = src_dir / data_tpl.format(episode_chunk=chunk, episode_index=old_ep)
        tbl = pq.read_table(pq_path)
        n = tbl.num_rows
        task = str((row.get("tasks") or ["default_task"])[0])
        t_idx = task_to_idx.setdefault(task, len(task_to_idx))
        rebuilt = tbl.set_column(
            tbl.schema.get_field_index("episode_index"),
            "episode_index",
            pa.array([new_ep_idx] * n, type=pa.int64()),
        )
        if "index" in rebuilt.column_names:
            rebuilt = rebuilt.set_column(
                rebuilt.schema.get_field_index("index"),
                "index",
                pa.array(list(range(global_idx, global_idx + n)), type=pa.int64()),
            )
        if "task_index" in rebuilt.column_names:
            rebuilt = rebuilt.set_column(
                rebuilt.schema.get_field_index("task_index"),
                "task_index",
                pa.array([t_idx] * n, type=pa.int64()),
            )
        all_tables.append(rebuilt)
        ep_meta_rows.append(
            {
                "episode_index": new_ep_idx,
                "tasks": [task],
                "length": n,
                "dataset_from_index": global_idx,
                "dataset_to_index": global_idx + n,
                "data/chunk_index": 0,
                "data/file_index": 0,
            }
        )
        global_idx += n
        for cam in cam_keys:
            src_vids_by_cam[cam].append(
                src_dir / video_tpl.format(episode_chunk=chunk, video_key=cam, episode_index=old_ep)
            )

    (out_dir / "data" / "chunk-000").mkdir(parents=True, exist_ok=True)
    merged = pa.concat_tables(all_tables)
    pq.write_table(merged, out_dir / "data" / "chunk-000" / "file-000.parquet")

    for cam, vlist in src_vids_by_cam.items():
        dst_mp4 = out_dir / "videos" / cam / "chunk-000" / "file-000.mp4"
        ts_ranges = concat_videos_to_v3(vlist, dst_mp4, fps=fps)
        for meta_row, (t0, t1) in zip(ep_meta_rows, ts_ranges, strict=True):
            meta_row[f"videos/{cam}/chunk_index"] = 0
            meta_row[f"videos/{cam}/file_index"] = 0
            meta_row[f"videos/{cam}/from_timestamp"] = t0
            meta_row[f"videos/{cam}/to_timestamp"] = t1

    kept_old_indices = {int(r["episode_index"]) for r in kept_rows}
    write_v3_meta_files(
        out_dir,
        info,
        merged,
        ep_meta_rows,
        task_to_idx,
        global_idx,
        src_dir=src_dir,
        kept_old_indices=kept_old_indices,
    )
    return global_idx


def _has_official_lerobot_dataset() -> bool:
    return (
        importlib.util.find_spec("lerobot") is not None
        and importlib.util.find_spec("datasets") is not None
        and importlib.util.find_spec("pandas") is not None
    )


def _default_official_loader_check(out_dir: Path) -> bool:
    if not _has_official_lerobot_dataset():
        return False
    from lerobot.datasets.lerobot_dataset import LeRobotDataset

    ds = LeRobotDataset("local/robocollect_export", root=out_dir)
    sample = ds[0]
    task_val = sample.get("task")
    return len(ds) > 0 and isinstance(task_val, str) and bool(task_val.strip())


def _run_official_loader_gate(
    checker: Callable[[Path], bool], out_dir: Path, rep: ExportV3Report
) -> ExportV3Report:
    rep.official_loader_checked = True
    try:
        passed = bool(checker(out_dir))
    except Exception as exc:
        rep.official_loader_passed = False
        rep.ok = False
        rep.error = f"Official LeRobotDataset loader verification failed: {exc}"
        return rep
    rep.official_loader_passed = passed
    rep.ok = passed
    if not passed:
        rep.error = "Official LeRobotDataset loader verification failed"
    return rep


def export_dataset_v3(
    src_dir: Path,
    out_dir: Path,
    *,
    exclude_red: bool = False,
    exclude_filled: bool = False,
    overwrite: bool = False,
    official_loader_check: Callable[[Path], bool] | None = None,
) -> ExportV3Report:
    """Verify a v2.1 dataset, filter optional red/filled episodes, and export LeRobot v3.0."""
    src_dir = Path(src_dir).resolve()
    out_dir = Path(out_dir).resolve()
    rep = ExportV3Report(ok=False, source_dir=str(src_dir), output_dir=str(out_dir))

    ver = verify_dataset(src_dir, decode_videos=False)
    if not ver.ok:
        rep.error = f"Source dataset failed robocollect verify: {sorted(ver.codes())}"
        return rep

    info = json.loads((src_dir / "meta" / "info.json").read_text(encoding="utf-8"))
    ep_rows = _read_jsonl(src_dir / "meta" / "episodes.jsonl")
    excluded = _filter_excluded_indices(
        src_dir, exclude_red=exclude_red, exclude_filled=exclude_filled
    )
    kept = [r for r in ep_rows if int(r["episode_index"]) not in excluded]
    skipped = [int(r["episode_index"]) for r in ep_rows if int(r["episode_index"]) in excluded]
    rep.skipped_indices = sorted(skipped)
    rep.episodes_skipped = len(rep.skipped_indices)
    if not kept:
        rep.error = "No episodes left after applying export filters"
        return rep

    if out_dir.exists():
        if not overwrite:
            rep.error = f"Output directory already exists: {out_dir}"
            return rep
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    total_frames = _build_v3_parquet_and_meta(src_dir, out_dir, info, kept)
    rep.episodes_exported = len(kept)
    rep.total_frames = total_frames

    if official_loader_check is not None:
        return _run_official_loader_gate(official_loader_check, out_dir, rep)

    if _has_official_lerobot_dataset():
        return _run_official_loader_gate(_default_official_loader_check, out_dir, rep)

    rep.ok = True
    return rep
