"""LeRobot physical robot adapter reusing LeRobot Robot/Teleoperator APIs cleanly."""

from __future__ import annotations

import importlib.util
import time
from typing import Any

import numpy as np

from ...preflight.checks import PreflightCheck
from ..protocol import AdapterInfo, CameraSpec, CapturedStep, HardwareAdapter
from .camera_bridge import MultiUsbCameraBridge, partition_camera_configs


def lerobot_extra_installed() -> bool:
    """Return True when the optional `lerobot` package is importable."""
    return importlib.util.find_spec("lerobot") is not None


def _extract_vector(mapping: dict[str, Any], keys: tuple[str, ...]) -> np.ndarray:
    if keys:
        vals = [float(mapping.get(k, 0.0)) for k in keys]
        return np.asarray(vals, dtype=np.float32)
    numeric = [float(v) for v in mapping.values() if isinstance(v, (int, float, np.floating))]
    return np.asarray(numeric, dtype=np.float32)


def _infer_joint_keys(obs: dict[str, Any]) -> tuple[str, ...]:
    return tuple(
        k for k, v in obs.items()
        if isinstance(v, (int, float, np.floating)) and not isinstance(v, bool)
    )


def _extract_passthrough_images(
    obs: dict[str, Any], passthrough_names: set[str]
) -> dict[str, np.ndarray]:
    images: dict[str, np.ndarray] = {}
    for name in passthrough_names:
        val = obs.get(name)
        if val is None:
            val = obs.get(f"observation.images.{name}")
        if isinstance(val, np.ndarray) and val.ndim == 3:
            images[f"observation.images.{name}"] = np.asarray(val, dtype=np.uint8)
    return images


class LeRobotHardwareAdapter(HardwareAdapter):
    """Thin real-robot adapter delegating motors/teleop to LeRobot with dual camera support."""

    def __init__(
        self,
        *,
        robot_type: str = "so101_follower",
        fps: int = 30,
        width: int = 640,
        height: int = 480,
        cameras: dict[str, dict[str, Any]] | None = None,
        robot: Any | None = None,
        teleop: Any | None = None,
        robot_config: Any | None = None,
        teleop_config: Any | None = None,
        joint_names: tuple[str, ...] = (),
    ) -> None:
        self._robot_type = robot_type
        self._fps = int(fps)
        self._width = int(width)
        self._height = int(height)
        self._robot = robot
        self._teleop = teleop
        self._robot_config = robot_config
        self._teleop_config = teleop_config
        self._joint_names = tuple(joint_names)
        self._connected = False
        self._last_skew_ms = 0.0
        self._last_stale: tuple[str, ...] = ()

        usb_cfgs, pt_cfgs = partition_camera_configs(dict(cameras or {}))
        self._usb_cfgs = usb_cfgs
        self._passthrough_cfgs = pt_cfgs
        self._usb_bridge = MultiUsbCameraBridge(
            usb_cfgs, default_fps=self._fps, default_width=self._width, default_height=self._height
        )
        all_cams = {**usb_cfgs, **pt_cfgs}
        self._cameras = tuple(
            CameraSpec(
                f"observation.images.{name}",
                int(cfg.get("width", self._width)),
                int(cfg.get("height", self._height)),
                int(cfg.get("fps", self._fps)),
            )
            for name, cfg in all_cams.items()
        )

    @property
    def camera_routes(self) -> dict[str, str]:
        """Expose which cameras run on RoboCollect USB threads vs LeRobot passthrough."""
        routes = {k: "robocollect_usb" for k in self._usb_cfgs}
        routes.update({k: "lerobot_passthrough" for k in self._passthrough_cfgs})
        return routes

    def info(self) -> AdapterInfo:
        available = self._robot is not None or lerobot_extra_installed()
        reason = (
            ""
            if available
            else (
                "Optional [lerobot] extra not installed "
                "(pip install 'robocollect-station[lerobot]')"
            )
        )
        names = self._joint_names or (
            "shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper",
        )
        return AdapterInfo(
            adapter_id="lerobot_robot",
            label=f"LeRobot Real Robot ({self._robot_type})",
            robot_type=self._robot_type,
            fps=self._fps,
            state_dim=len(names),
            action_dim=len(names),
            joint_names=names,
            cameras=self._cameras,
            mode="hardware_robot",
            available=available,
            unavailable_reason=reason,
        )

    def _ensure_instances(self) -> None:
        if self._robot is not None:
            return
        if not lerobot_extra_installed():
            raise RuntimeError(self.info().unavailable_reason)
        if self._robot_config is None:
            raise RuntimeError("LeRobotHardwareAdapter requires `robot` or `robot_config`")
        from lerobot.robots import make_robot_from_config

        if hasattr(self._robot_config, "cameras"):
            # Strip plain USB cameras handled by RoboCollect; keep RealSense/ZMQ passthrough intact
            orig = dict(getattr(self._robot_config, "cameras", {}) or {})
            kept = {k: v for k, v in orig.items() if k in self._passthrough_cfgs}
            self._robot_config.cameras = kept
        self._robot = make_robot_from_config(self._robot_config)
        if self._teleop is None and self._teleop_config is not None:
            from lerobot.teleoperators import make_teleoperator_from_config

            self._teleop = make_teleoperator_from_config(self._teleop_config)

    def open(self) -> None:
        self._ensure_instances()
        if not self._connected:
            assert self._robot is not None
            self._robot.connect()
            if self._teleop is not None:
                self._teleop.connect()
            self._usb_bridge.open()
            self._connected = True

    def close(self) -> None:
        self._usb_bridge.close()
        if self._connected:
            if self._teleop is not None:
                self._teleop.disconnect()
            if self._robot is not None:
                self._robot.disconnect()
            self._connected = False

    def probe(self) -> dict[str, Any]:
        try:
            self.open()
            t0 = time.perf_counter()
            step = self.read_step(0, 0.0)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            return {
                "ok": True,
                "adapter_id": "lerobot_robot",
                "robot_type": self._robot_type,
                "sample_ms": round(elapsed_ms, 3),
                "cameras_ready": list(step.images.keys()),
                "camera_routes": self.camera_routes,
                "state_shape": list(step.state.shape),
            }
        except Exception as exc:
            return {"ok": False, "adapter_id": "lerobot_robot", "error": str(exc)}

    def get_sync_status(self) -> dict[str, Any]:
        mode = "approx_time_sync" if self._usb_cfgs else "lerobot_passthrough"
        return {
            "sync_mode": mode,
            "reference_clock": "perf_counter_ns",
            "max_skew_ms": 15.0,
            "last_skew_ms": round(self._last_skew_ms, 3),
            "stale_streams": list(self._last_stale),
        }

    def extra_preflight_checks(self) -> tuple[Any, ...]:
        if not self._usb_cfgs:
            return ()

        def _check_usb_fps() -> PreflightCheck:
            measured = self._usb_bridge.measure_sustained_fps(duration_s=0.5)
            floor = self._fps * 0.80
            slow = {k: v for k, v in measured.items() if v < floor}
            passed = len(slow) == 0
            return PreflightCheck(
                check_id="usb_camera_sustained_fps",
                title="USB Camera Sustained FPS",
                passed=passed,
                summary=f"Measured {measured}" if passed else f"Below {floor:.1f}Hz floor: {slow}",
                remediation="" if passed else "Lower camera resolution or split USB root hubs.",
                metrics={"measured_fps": measured, "floor_fps": floor},
            )

        return (_check_usb_fps,)

    def read_step(self, step_index: int, elapsed_s: float) -> CapturedStep:
        if not self._connected:
            self.open()
        assert self._robot is not None
        ts_ns = time.perf_counter_ns()
        obs = dict(self._robot.get_observation())
        if not self._joint_names:
            self._joint_names = _infer_joint_keys(obs)

        action_map = dict(self._teleop.get_action()) if self._teleop is not None else obs
        if self._teleop is not None:
            self._robot.send_action(action_map)

        state = _extract_vector(obs, self._joint_names)
        action = _extract_vector(action_map, self._joint_names)

        images = _extract_passthrough_images(obs, set(self._passthrough_cfgs.keys()))
        cam_status = {k: "ok" for k in images}
        stream_ts = {k: ts_ns for k in images}
        offsets: dict[str, float] = {k: 0.0 for k in images}
        skew_ms = 0.0

        if self._usb_cfgs:
            bundle = self._usb_bridge.align_latest()
            skew_ms = bundle.skew_ms
            self._last_skew_ms = skew_ms
            self._last_stale = bundle.stale_streams
            stream_ts.update(bundle.stream_timestamps_ns)
            offsets.update(bundle.per_stream_offset_ms)
            for le_key in self._usb_bridge.camera_keys:
                sample = bundle.samples.get(le_key)
                if sample is not None:
                    images[le_key] = sample.payload
                    cam_status[le_key] = "stale" if le_key in bundle.stale_streams else "ok"
                else:
                    images[le_key] = np.zeros((self._height, self._width, 3), dtype=np.uint8)
                    cam_status[le_key] = "dropped"

        return CapturedStep(
            seq=step_index,
            timestamp_s=round(elapsed_s, 6),
            monotonic_ns=ts_ns,
            state=state,
            action=action,
            images=images,
            camera_status=cam_status,
            stream_timestamps_ns=stream_ts,
            per_stream_offset_ms=offsets,
            sync_skew_ms=skew_ms,
            sync_mode="approx_time_sync" if self._usb_cfgs else "lerobot_passthrough",
        )
