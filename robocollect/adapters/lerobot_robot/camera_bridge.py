"""Dual-path camera bridge: RoboCollect async USB threads + LeRobot native passthrough."""

from __future__ import annotations

import ast
import json
import re
import threading
import time
from typing import Any

from ...sync import AlignedBundle, ApproximateTimeSynchronizer, StreamSample, SyncPolicy

_KEY_RE = re.compile(
    r"""('(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")|([{\s,])([A-Za-z_][A-Za-z0-9_.-]*)\s*:"""
)
_VAL_RE = re.compile(
    r"""('(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")|(:\s*)([A-Za-z_/][A-Za-z0-9_./-]*)(?=\s*[,}])"""
)
_YAML_BOOL_MAP = {
    "true": "True",
    "false": "False",
    "null": "None",
    "True": "True",
    "False": "False",
    "None": "None",
}


def _normalize_draccus_flow_dict(text: str) -> str:
    """Convert LeRobot/draccus YAML-flow dicts (unquoted keys/values) into Python literals."""
    step1 = _KEY_RE.sub(
        lambda m: m.group(1) if m.group(1) is not None else f'{m.group(2)}"{m.group(3)}":',
        text,
    )
    return _VAL_RE.sub(
        lambda m: (
            m.group(1)
            if m.group(1) is not None
            else f"{m.group(2)}{_YAML_BOOL_MAP.get(m.group(3), repr(m.group(3)))}"
        ),
        step1,
    )


def import_lerobot_camera_config(raw: str | dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Parse a LeRobot `--robot.cameras` JSON/draccus/Python-literal string or dict."""
    if isinstance(raw, dict):
        parsed: Any = raw
    else:
        text = raw.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except ValueError:
            try:
                parsed = ast.literal_eval(text)
            except (SyntaxError, ValueError):
                parsed = ast.literal_eval(_normalize_draccus_flow_dict(text))
    if not isinstance(parsed, dict):
        raise ValueError("Camera configuration must be a mapping of camera_name -> config dict")
    out: dict[str, dict[str, Any]] = {}
    for key, cfg in parsed.items():
        if isinstance(cfg, dict):
            out[str(key)] = dict(cfg)
    return out


def _is_plain_usb_camera(cfg: dict[str, Any]) -> bool:
    cam_type = str(cfg.get("type", "opencv")).lower()
    if cam_type in ("intelrealsense", "realsense", "zmq", "zed", "oak"):
        return False
    return cam_type in ("opencv", "usb", "uvc", "")


def partition_camera_configs(
    cameras: dict[str, dict[str, Any]],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """Split cameras into (robocollect_async_usb, lerobot_native_passthrough)."""
    usb_cams: dict[str, dict[str, Any]] = {}
    passthrough: dict[str, dict[str, Any]] = {}
    for name, cfg in cameras.items():
        if _is_plain_usb_camera(cfg):
            usb_cams[name] = dict(cfg)
        else:
            passthrough[name] = dict(cfg)
    return usb_cams, passthrough


class MultiUsbCameraBridge:
    """Owns async OpenCV capture threads for plain USB cameras with hardware timestamps."""

    def __init__(
        self,
        usb_configs: dict[str, dict[str, Any]],
        *,
        default_fps: int = 30,
        default_width: int = 640,
        default_height: int = 480,
        sync_policy: SyncPolicy | None = None,
    ) -> None:
        self._configs = {k: dict(v) for k, v in usb_configs.items()}
        self._default_fps = int(default_fps)
        self._default_w = int(default_width)
        self._default_h = int(default_height)
        self._le_keys = tuple(f"observation.images.{k}" for k in self._configs)
        self._sync = ApproximateTimeSynchronizer(self._le_keys, policy=sync_policy or SyncPolicy())
        self._caps: dict[str, Any] = {}
        self._threads: list[threading.Thread] = []
        self._stop_evt = threading.Event()
        self._frame_counts: dict[str, int] = {k: 0 for k in self._le_keys}

    @property
    def camera_keys(self) -> tuple[str, ...]:
        return self._le_keys

    def _worker(self, le_key: str, cap: Any, width: int, height: int) -> None:
        import cv2

        while not self._stop_evt.is_set():
            ok, bgr = cap.read()
            ts_ns = time.perf_counter_ns()
            if not ok or bgr is None:
                time.sleep(0.005)
                continue
            resized = cv2.resize(bgr, (width, height), interpolation=cv2.INTER_AREA)
            rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
            self._frame_counts[le_key] = self._frame_counts.get(le_key, 0) + 1
            self._sync.push(StreamSample(le_key, ts_ns, ts_ns, rgb))

    def open(self) -> None:
        if not self._configs or self._caps:
            return
        import cv2

        self._stop_evt.clear()
        self._sync.clear()
        opened: dict[str, tuple[Any, int, int]] = {}
        try:
            for short_name, cfg in self._configs.items():
                le_key = f"observation.images.{short_name}"
                idx = cfg.get("index_or_path", cfg.get("camera_index", 0))
                w = int(cfg.get("width", self._default_w))
                h = int(cfg.get("height", self._default_h))
                fps = int(cfg.get("fps", self._default_fps))
                cap = cv2.VideoCapture(idx)
                if not cap.isOpened():
                    cap.release()
                    raise RuntimeError(f"Unable to open USB camera {short_name} ({idx})")
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, w)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, h)
                cap.set(cv2.CAP_PROP_FPS, fps)
                opened[le_key] = (cap, w, h)
        except Exception:
            for cap, _, _ in opened.values():
                cap.release()
            raise

        self._caps = {k: v[0] for k, v in opened.items()}
        for le_key, (cap, w, h) in opened.items():
            th = threading.Thread(
                target=self._worker, args=(le_key, cap, w, h), name=f"rc-lr-{le_key}", daemon=True
            )
            th.start()
            self._threads.append(th)

    def close(self) -> None:
        self._stop_evt.set()
        for th in self._threads:
            th.join(timeout=1.5)
        self._threads.clear()
        for cap in self._caps.values():
            cap.release()
        self._caps.clear()
        self._sync.clear()

    def align_latest(self) -> AlignedBundle:
        return self._sync.align()

    def measure_sustained_fps(self, duration_s: float = 0.6) -> dict[str, float]:
        """Measure actual per-camera USB frame rates for Windows/Linux preflight checks."""
        if not self._configs:
            return {}
        self.open()
        start_counts = dict(self._frame_counts)
        t0 = time.perf_counter()
        time.sleep(max(0.1, duration_s))
        elapsed = max(0.05, time.perf_counter() - t0)
        return {
            k: round((self._frame_counts.get(k, 0) - start_counts.get(k, 0)) / elapsed, 2)
            for k in self._le_keys
        }
