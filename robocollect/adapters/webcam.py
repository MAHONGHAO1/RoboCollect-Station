"""Optional local webcam adapter powered by opencv-python-headless."""

from __future__ import annotations

import importlib.util
import math
import time
from typing import Any

import numpy as np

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
    """Captures live RGB frames from a local USB/laptop camera plus smooth proxy joints."""

    def __init__(
        self, *, device_index: int = 0, fps: int = 30, width: int = 640, height: int = 480
    ) -> None:
        self._device_index = int(device_index)
        self._fps = int(fps)
        self._width = int(width)
        self._height = int(height)
        self._cap: Any = None
        self._cameras = (
            CameraSpec("observation.images.cam_webcam", self._width, self._height, self._fps),
        )

    def info(self) -> AdapterInfo:
        installed = webcam_extra_installed()
        reason = (
            ""
            if installed
            else "Optional [camera] extra not installed (pip install 'robocollect-station[camera]')"
        )
        return AdapterInfo(
            adapter_id="webcam",
            label="Local Webcam + Proxy Arm ([camera])",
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

    def open(self) -> None:
        if not webcam_extra_installed():
            raise RuntimeError(self.info().unavailable_reason)
        if self._cap is not None and self._cap.isOpened():
            return
        import cv2

        cap = cv2.VideoCapture(self._device_index)
        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"Unable to open local webcam index {self._device_index}")
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self._width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self._height)
        cap.set(cv2.CAP_PROP_FPS, self._fps)
        self._cap = cap

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None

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
            }
        except RuntimeError as exc:
            return {"ok": False, "adapter_id": "webcam", "error": str(exc)}

    def _proxy_joints(self, t_sec: float) -> np.ndarray:
        freqs = np.array([0.35, 0.42, 0.50, 0.30, 0.45, 0.25])
        phases = np.array([0.0, 0.7, 1.4, 2.1, 0.4, 1.1])
        return np.asarray(0.45 * np.sin(2.0 * math.pi * freqs * t_sec + phases), dtype=np.float32)

    def read_step(self, step_index: int, elapsed_s: float) -> CapturedStep:
        if self._cap is None:
            self.open()
        import cv2

        ok, bgr = self._cap.read()
        if not ok or bgr is None:
            raise RuntimeError("Webcam returned empty frame")
        resized = cv2.resize(bgr, (self._width, self._height), interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        dt = 1.0 / float(self._fps)
        return CapturedStep(
            seq=step_index,
            timestamp_s=round(elapsed_s, 6),
            monotonic_ns=time.perf_counter_ns(),
            state=self._proxy_joints(elapsed_s),
            action=self._proxy_joints(elapsed_s + dt),
            images={"observation.images.cam_webcam": rgb},
            camera_status={"observation.images.cam_webcam": "ok"},
        )
