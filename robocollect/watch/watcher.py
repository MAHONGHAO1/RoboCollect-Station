"""Zero-intrusion CompanionWatchController managing read-only folder polling and live QC."""

from __future__ import annotations

import base64
import hashlib
import io
import threading
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from ..qc.kinematics import DeskBounds
from ..qc.runner import EpisodeQCEngine, load_qc_ledger
from ..qc.types import EpisodeQCReport, QCThresholds
from ..version import APP_VERSION
from .loaders import EpisodeRef, detect_watch_format, discover_episodes, load_episode_sample
from .stability import FileStabilityTracker


def default_watch_state_dir(watch_dir: Path) -> Path:
    """Keep all watch ledger/coverage files strictly OUTSIDE the watched dataset tree."""
    digest = hashlib.sha1(str(watch_dir.resolve()).encode("utf-8")).hexdigest()[:12]
    return Path.home() / ".cache" / "robocollect" / "watch" / digest


def _encode_jpeg_b64(rgb: np.ndarray, *, max_width: int = 360) -> str:
    img = Image.fromarray(np.asarray(rgb, dtype=np.uint8), mode="RGB")
    if img.width > max_width:
        ratio = max_width / float(img.width)
        img = img.resize((max_width, max(1, int(img.height * ratio))), Image.Resampling.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=75)
    return base64.b64encode(buf.getvalue()).decode("ascii")


class CompanionWatchController:
    """Read-only folder monitor emitting 1-second QC traffic lights and coverage updates."""

    def __init__(
        self,
        watch_dir: Path,
        *,
        state_dir: Path | None = None,
        stable_ms: float = 400.0,
        poll_interval_s: float = 0.5,
        thresholds: QCThresholds | None = None,
    ) -> None:
        self._watch_dir = Path(watch_dir).expanduser().resolve()
        self._state_dir = (
            Path(state_dir).expanduser().resolve()
            if state_dir is not None
            else default_watch_state_dir(self._watch_dir)
        )
        self._lock = threading.RLock()
        self._poll_lock = threading.Lock()
        self._stability = FileStabilityTracker(stable_ms=stable_ms)
        self._poll_s = max(0.05, float(poll_interval_s))
        self._ledger_path = self._state_dir / "qc_ledger.jsonl"
        self._qc = EpisodeQCEngine(
            thresholds=thresholds,
            state_dir=self._state_dir,
            ledger_path=self._ledger_path,
        )
        self._seen_keys: set[tuple[str, int]] = set()
        self._format = detect_watch_format(self._watch_dir)
        self._watcher_status = "watching"
        self._latest_report: dict[str, Any] | None = None
        self._latest_previews: dict[str, str] = {}
        self._counts: dict[str, int] = {"green": 0, "yellow": 0, "red": 0}
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None
        self._hydrate_existing_ledger()

    def _hydrate_existing_ledger(self) -> None:
        rows = load_qc_ledger(self._ledger_path, limit=500)
        for row in rows:
            light = str(row.get("light", ""))
            if light in self._counts:
                self._counts[light] += 1
            src = str(row.get("source_path", ""))
            ep = int(row.get("episode_index", -1))
            if ep >= 0:
                self._seen_keys.add((src, ep))
        if rows:
            self._latest_report = rows[-1]

    @property
    def watch_dir(self) -> Path:
        return self._watch_dir

    @property
    def state_dir(self) -> Path:
        return self._state_dir

    def _process_ref(self, ref: EpisodeRef) -> EpisodeQCReport | None:
        key = (str(ref.data_path), ref.episode_index)
        if key in self._seen_keys:
            return None
        sample = load_episode_sample(ref)
        report, _ = self._qc.evaluate(sample, persist=True, update_coverage=True)
        previews: dict[str, str] = {}
        for cam, frames in sample.sampled_frames.items():
            if frames:
                previews[cam] = _encode_jpeg_b64(frames[len(frames) // 2])
        with self._lock:
            self._seen_keys.add(key)
            self._latest_report = report.to_dict()
            self._latest_previews = previews
            self._counts[report.light] = self._counts.get(report.light, 0) + 1
        return report

    def poll_once(self) -> list[EpisodeQCReport]:
        """Execute one deterministic read-only discovery + QC pass over ``watch_dir``."""
        with self._poll_lock:
            fmt = detect_watch_format(self._watch_dir)
            refs, status = discover_episodes(self._watch_dir, fmt, self._stability)
            new_reports: list[EpisodeQCReport] = []
            for ref in refs:
                try:
                    rep = self._process_ref(ref)
                    if rep is not None:
                        new_reports.append(rep)
                except Exception:
                    status = "awaiting_flush"
            with self._lock:
                self._format = fmt
                self._watcher_status = status
            return new_reports

    def _loop(self) -> None:
        while not self._stop_evt.is_set():
            self.poll_once()
            self._stop_evt.wait(self._poll_s)

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_evt.clear()
            self._thread = threading.Thread(target=self._loop, name="rc-watch", daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop_evt.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None

    def set_desk_bounds(self, corners: dict[str, list[float]]) -> dict[str, Any]:
        bounds = DeskBounds.from_dict(corners)
        return self._qc.coverage.set_desk_bounds(bounds)

    def reset_coverage(self, task: str | None = None) -> None:
        self._qc.coverage.reset(task=task)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            task = str(self._latest_report.get("task", "")) if self._latest_report else ""
            cov = self._qc.coverage.snapshot(task).to_dict()
            return {
                "app_version": APP_VERSION,
                "ui_mode": "watch",
                "watch_dir": str(self._watch_dir),
                "state_dir": str(self._state_dir),
                "detected_format": self._format,
                "watcher_status": self._watcher_status,
                "read_only": True,
                "counts": dict(self._counts),
                "latest_report": self._latest_report,
                "coverage": cov,
                "desk_bounds": self._qc.coverage.get_desk_bounds(),
                "preview_frames": dict(self._latest_previews),
                "ledger": load_qc_ledger(self._ledger_path, limit=60),
            }
