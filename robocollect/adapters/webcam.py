"""Multi-camera local USB webcam adapter with async capture & ApproximateTimeSync."""

from __future__ import annotations

import importlib.util
import math
import threading
import time
from typing import Any

import numpy as np

from ..calibration import load_station_calibration
from ..sync import ApproximateTimeSynchronizer, StreamSample, SyncPolicy
from .protocol import AdapterInfo, CameraSpec, CapturedStep, HardwareAdapter

WEBCAM_JOINT_NAMES: tuple[str, ...] = (
    "shoulder_pan",
    "shoulder_lift",
    "elbow_flex",
    "wrist_flex",
    "wrist_roll",
    "gripper",
)


def webcam_extra_installed() -> bool:
    """Return True when cv2 is importable without importing heavy libraries eagerly."""
    return importlib.util.find_spec("cv2") is not None


class WebcamAdapter(HardwareAdapter):
    """Captures live RGB frames from one or more USB cameras with async time sync."""

    def __init__(
        self,
        *,
        device_index: int = 0,
        camera_indices: tuple[int, ...] | None = None,
        fps: int = 30,
        width: int = 640,
        height: int = 480,
        sync_policy: SyncPolicy | None = None,
    ) -> None:
        indices = tuple(int(i) for i in camera_indices) if camera_indices else (int(device_index),)
        self._indices = indices
        self._fps = int(fps)
        self._width = int(width)
        self._height = int(height)
        self._caps: dict[str, Any] = {}
        self._threads: list[threading.Thread] = []
        self._stop_evt = threading.Event()
        self._last_skew_ms = 0.0
        self._last_stale: tuple[str, ...] = ()
        keys: tuple[str, ...]
        if len(indices) == 1:
            keys = ("observation.images.cam_webcam",)
        else:
            keys = tuple(f"observation.images.cam_usb_{idx}" for idx in indices)
        self._cam_keys = keys
        self._cameras = tuple(CameraSpec(k, self._width, self._height, self._fps) for k in keys)
        self._sync = ApproximateTimeSynchronizer(keys, policy=sync_policy or SyncPolicy())

    def info(self) -> AdapterInfo:
        installed = webcam_extra_installed()
        reason = (
            ""
            if installed
            else "Optional [camera] extra not installed (pip install 'robocollect-station[camera]')"
        )
        return AdapterInfo(
            adapter_id="webcam",
            label="Local USB Multi-Cam + Proxy Arm ([camera])",
            robot_type="webcam_proxy_6dof",
            fps=self._fps,
            state_dim=len(WEBCAM_JOINT_NAMES),
            action_dim=len(WEBCAM_JOINT_NAMES),
            joint_names=WEBCAM_JOINT_NAMES,
            cameras=self._cameras,
            mode="hardware_camera",
            available=installed,
            unavailable_reason=reason,
        )

    def _capture_worker(self, cam_key: str, cap: Any) -> None:
        import cv2

        while not self._stop_evt.is_set():
            ok, bgr = cap.read()
            ts_ns = time.perf_counter_ns()
            if not ok or bgr is None:
                time.sleep(0.005)
                continue
            resized = cv2.resize(bgr, (self._width, self._height), interpolation=cv2.INTER_AREA)
            rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
            self._sync.push(StreamSample(cam_key, ts_ns, ts_ns, rgb))

    def open(self) -> None:
        if not webcam_extra_installed():
            raise RuntimeError(self.info().unavailable_reason)
        if self._caps:
            return
        import cv2

        self._stop_evt.clear()
        self._sync.clear()
        opened: dict[str, Any] = {}
        try:
            for cam_key, dev_idx in zip(self._cam_keys, self._indices, strict=True):
                cap = cv2.VideoCapture(dev_idx)
                if not cap.isOpened():
                    cap.release()
                    raise RuntimeError(f"Unable to open local webcam index {dev_idx}")
                cap.set(cv2.CAP_PROP_FRAME_WIDTH, self._width)
                cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self._height)
                cap.set(cv2.CAP_PROP_FPS, self._fps)
                opened[cam_key] = cap
        except Exception:
            for cap in opened.values():
                cap.release()
            raise

        self._caps = opened
        for cam_key, cap in self._caps.items():
            th = threading.Thread(
                target=self._capture_worker,
                args=(cam_key, cap),
                name=f"rc-usb-{cam_key.rsplit('.', 1)[-1]}",
                daemon=True,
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

    def get_calibration(self) -> dict[str, Any]:
        key = "webcam_" + "_".join(str(i) for i in self._indices)
        saved = load_station_calibration(key)
        return saved if saved is not None else super().get_calibration()

    def get_sync_status(self) -> dict[str, Any]:
        return {
            "sync_mode": "approx_time_sync",
            "reference_clock": "perf_counter_ns",
            "max_skew_ms": self._sync.policy.max_skew_ms,
            "last_skew_ms": round(self._last_skew_ms, 3),
            "stale_streams": list(self._last_stale),
        }

    def probe(self) -> dict[str, Any]:
        if not webcam_extra_installed():
            return {"ok": False, "adapter_id": "webcam", "error": self.info().unavailable_reason}
        try:
            self.open()
            t0 = time.perf_counter()
            step = self.read_step(0, 0.0)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return {
                "ok": True,
                "adapter_id": "webcam",
                "sample_ms": round(elapsed_ms, 3),
                "cameras_ready": list(step.images.keys()),
                "state_shape": list(step.state.shape),
                "sync_mode": step.sync_mode,
                "sync_skew_ms": step.sync_skew_ms,
            }
        except RuntimeError as exc:
            return {"ok": False, "adapter_id": "webcam", "error": str(exc)}

    def _proxy_joints(self, t_sec: float) -> np.ndarray:
        freqs = np.array([0.35, 0.42, 0.50, 0.30, 0.45, 0.25])
        phases = np.array([0.0, 0.7, 1.4, 2.1, 0.4, 1.1])
        return np.asarray(0.45 * np.sin(2.0 * math.pi * freqs * t_sec + phases), dtype=np.float32)

    def read_step(self, step_index: int, elapsed_s: float) -> CapturedStep:
        if not self._caps:
            self.open()
        deadline = time.monotonic() + 1.5
        bundle = self._sync.align()
        while len(bundle.samples) < len(self._cam_keys) and time.monotonic() < deadline:
            time.sleep(0.01)
            bundle = self._sync.align()
        if not bundle.samples:
            raise RuntimeError("Webcam returned empty frame")

        images: dict[str, np.ndarray] = {}
        cam_status: dict[str, str] = {}
        for cam_key in self._cam_keys:
            sample = bundle.samples.get(cam_key)
            if sample is not None:
                images[cam_key] = sample.payload
                cam_status[cam_key] = "stale" if cam_key in bundle.stale_streams else "ok"
            else:
                images[cam_key] = np.zeros((self._height, self._width, 3), dtype=np.uint8)
                cam_status[cam_key] = "dropped"

        self._last_skew_ms = bundle.skew_ms
        self._last_stale = bundle.stale_streams
        dt = 1.0 / float(self._fps)
        return CapturedStep(
            seq=step_index,
            timestamp_s=round(elapsed_s, 6),
            monotonic_ns=bundle.ref_ts_ns,
            state=self._proxy_joints(elapsed_s),
            action=self._proxy_joints(elapsed_s + dt),
            images=images,
            camera_status=cam_status,
            stream_timestamps_ns=bundle.stream_timestamps_ns,
            per_stream_offset_ms=bundle.per_stream_offset_ms,
            sync_skew_ms=bundle.skew_ms,
            sync_mode="approx_time_sync",
        )
