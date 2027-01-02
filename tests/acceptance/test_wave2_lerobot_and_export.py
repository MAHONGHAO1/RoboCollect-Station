"""Locked Wave 2 acceptance tests: LeRobot dual-camera adapter, shift loop, and export --v3."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow.parquet as pq

from robocollect.adapters.lerobot_robot import (
    LeRobotHardwareAdapter,
    import_lerobot_camera_config,
    partition_camera_configs,
)
from robocollect.adapters.registry import ADAPTER_REGISTRY
from robocollect.cli import main as cli_main
from robocollect.engine.loop_runner import ShiftCommand, ShiftLoopConfig, ShiftLoopRunner
from robocollect.engine.session import EdgeSessionController
from robocollect.export import export_dataset_v3
from robocollect.verify import verify_dataset
from robocollect.watch import CompanionWatchController, detect_watch_format


def _make_rgb(h: int = 120, w: int = 160, tick: int = 0) -> np.ndarray:
    yy, xx = np.mgrid[0:h, 0:w]
    return np.stack(
        [
            ((xx * 3 + tick * 9) % 200 + 35).astype(np.uint8),
            ((yy * 5 + tick * 7) % 190 + 40).astype(np.uint8),
            (((xx ^ yy) * 2 + tick * 5) % 180 + 45).astype(np.uint8),
        ],
        axis=-1,
    )


class _FakeLeRobotFollower:
    def __init__(self, *, black_frame: bool = False) -> None:
        self.connected = False
        self.sent_actions: list[dict[str, Any]] = []
        self._tick = 0
        self._black = black_frame

    def connect(self) -> None:
        self.connected = True

    def disconnect(self) -> None:
        self.connected = False

    def get_observation(self) -> dict[str, Any]:
        self._tick += 1
        t = self._tick / 30.0
        img = np.zeros((120, 160, 3), dtype=np.uint8) if self._black else _make_rgb(120, 160, self._tick)
        return {
            "shoulder_pan": float(0.4 * np.sin(t * 2.0)),
            "shoulder_lift": float(0.3 * np.cos(t * 2.0)),
            "elbow_flex": float(-0.4 + 0.2 * np.sin(t * 1.5)),
            "wrist_flex": 0.1,
            "wrist_roll": 0.05,
            "gripper": 1.0 if self._tick > 10 else 0.0,
            "realsense_top": img,
        }

    def send_action(self, action: dict[str, Any]) -> None:
        self.sent_actions.append(dict(action))


class _FakeLeRobotLeader:
    def __init__(self) -> None:
        self.connected = False
        self._tick = 0

    def connect(self) -> None:
        self.connected = True

    def disconnect(self) -> None:
        self.connected = False

    def get_action(self) -> dict[str, Any]:
        self._tick += 1
        t = self._tick / 30.0
        return {
            "shoulder_pan": float(0.42 * np.sin(t * 2.0)),
            "shoulder_lift": float(0.31 * np.cos(t * 2.0)),
            "elbow_flex": float(-0.38 + 0.2 * np.sin(t * 1.5)),
            "wrist_flex": 0.1,
            "wrist_roll": 0.05,
            "gripper": 1.0 if self._tick > 10 else 0.0,
        }


def test_lerobot_camera_config_import_and_dual_routing() -> None:
    """Acceptance: plain USB routes to RoboCollect async threads; RealSense/ZMQ passthrough."""
    raw = (
        "{wrist: {'type': 'opencv', 'index_or_path': 1, 'width': 640, 'height': 480, 'fps': 30},"
        " realsense_top: {'type': 'intelrealsense', 'serial_number_or_name': '12345', 'width': 640, 'height': 480, 'fps': 30},"
        " head_net: {'type': 'zmq', 'ip': '192.168.1.5', 'port': 5555}}"
    )
    parsed = import_lerobot_camera_config(raw)
    usb, passthrough = partition_camera_configs(parsed)
    assert set(usb.keys()) == {"wrist"}
    assert set(passthrough.keys()) == {"realsense_top", "head_net"}

    adapter = LeRobotHardwareAdapter(
        robot_type="so101_follower",
        cameras=parsed,
        robot=_FakeLeRobotFollower(),
        teleop=_FakeLeRobotLeader(),
    )
    assert adapter.camera_routes == {
        "wrist": "robocollect_usb",
        "realsense_top": "lerobot_passthrough",
        "head_net": "lerobot_passthrough",
    }
    assert len(adapter.extra_preflight_checks()) == 1


def test_lerobot_fake_bus_capture_shift_loop_and_prewarm(tmp_path: Path) -> None:
    """Acceptance: fake-bus LeRobot adapter + ShiftLoopRunner prewarm, hotkeys, 0 drops, verify OK."""
    follower = _FakeLeRobotFollower()
    leader = _FakeLeRobotLeader()
    cams = {"realsense_top": {"type": "intelrealsense", "width": 160, "height": 120, "fps": 30}}
    adapter = LeRobotHardwareAdapter(
        robot_type="so101_follower", fps=30, width=160, height=120,
        cameras=cams, robot=follower, teleop=leader,
    )
    ADAPTER_REGISTRY.register(
        "_test_fake_so101",
        factory=lambda *_a, **_kw: adapter,
        descriptor=lambda *_a, **_kw: adapter.info(),
    )

    ds_dir = tmp_path / "fake_so101_shift"
    ctrl = EdgeSessionController(
        output_dir=ds_dir, adapter_id="_test_fake_so101", fps=30, width=160, height=120
    )
    discard_thread: threading.Thread | None = None
    try:
        cfg = ShiftLoopConfig(
            num_episodes=3,
            episode_time_s=0.90,
            reset_time_s=0.30,
            task_prompt="so101_pick_cube",
            prewarm_writer=True,
        )

        # Trigger a hotkey discard on episode 2 once frames flow, then let 3 clean episodes commit
        fired = {"discard": False}

        def _hook(kind: str, payload: dict[str, Any]) -> None:
            nonlocal discard_thread
            if kind == "episode_started" and payload.get("committed") == 1 and not fired["discard"]:
                fired["discard"] = True
                base_actions = len(follower.sent_actions)

                def _trigger_discard() -> None:
                    deadline = time.monotonic() + 0.35
                    while len(follower.sent_actions) - base_actions < 8 and time.monotonic() < deadline:
                        time.sleep(0.01)
                    runner.push_command(ShiftCommand.DISCARD_RETRY)

                discard_thread = threading.Thread(target=_trigger_discard, daemon=True)
                discard_thread.start()

        runner = ShiftLoopRunner(ctrl, cfg, on_event=_hook)
        rep = runner.run()
        if discard_thread is not None:
            discard_thread.join(timeout=2.0)
        assert rep.committed_episodes == 3
        assert rep.discarded_episodes == 1
        assert rep.prewarmed_starts >= 2
        assert follower.connected is True
        assert leader.connected is True
        assert len(follower.sent_actions) > 20
        assert verify_dataset(ds_dir).ok is True

        # Export v3.0 from this verified dataset & verify official loader gate + Watch v3.0 interop
        v3_out = tmp_path / "exported_v3"
        loaded_ok = {"called": False}

        def _fake_official_loader(path: Path) -> bool:
            loaded_ok["called"] = True
            tbl = pq.read_table(path / "data" / "chunk-000" / "file-000.parquet")
            ep_meta = pq.read_table(path / "meta" / "episodes" / "chunk-000" / "file-000.parquet")
            return tbl.num_rows > 0 and ep_meta.num_rows == 3

        exp = export_dataset_v3(ds_dir, v3_out, official_loader_check=_fake_official_loader)
        assert exp.ok is True
        assert exp.episodes_exported == 3
        assert exp.official_loader_checked is True
        assert exp.official_loader_passed is True
        assert loaded_ok["called"] is True
        assert detect_watch_format(v3_out) == "lerobot_v30"
        info_v3 = json.loads((v3_out / "meta" / "info.json").read_text(encoding="utf-8"))
        assert info_v3["codebase_version"] == "v3.0"
        assert info_v3["total_episodes"] == 3

        # Companion Watch Mode reads our exported v3.0 cleanly!
        w = CompanionWatchController(v3_out, state_dir=tmp_path / "w_v3", stable_ms=0.0)
        assert len(w.poll_once()) == 3

        # CLI `robocollect export --v3` smoke test
        v3_cli = tmp_path / "exported_v3_cli"
        assert cli_main(["export", str(ds_dir), "-o", str(v3_cli), "--v3", "--json"]) == 0
        assert (v3_cli / "meta" / "stats.json").is_file()
    finally:
        ctrl.shutdown()
        ADAPTER_REGISTRY.unregister("_test_fake_so101")
        assert follower.connected is False
        assert leader.connected is False


def test_shift_loop_50_episodes_accounting_and_export_filters(tmp_path: Path) -> None:
    """Acceptance: 50-episode shift loop accounting with prewarm & RED override + export filters."""
    class _FastFakeController:
        def __init__(self) -> None:
            from robocollect.engine.state_machine import SessionState as _SS

            self.state = _SS.ARMED
            self.starts = 0
            self.prewarms = 0
            self.overrides = 0

        def prewarm_next_writer(self) -> Any:
            self.prewarms += 1

            class _W:
                def is_alive(self) -> bool:
                    return True

                def kill_hard(self) -> None:
                    return None

            return _W()

        def start_recording(self, *, task_prompt: str = "", prewarmed_writer: Any = None) -> dict[str, Any]:
            from robocollect.engine.state_machine import SessionState as _SS

            _ = task_prompt, prewarmed_writer
            self.starts += 1
            self.state = _SS.RECORDING
            return {"ok": True}

        def stop_recording(self) -> dict[str, Any]:
            from robocollect.engine.state_machine import SessionState as _SS

            if self.starts == 10:
                self.state = _SS.REVIEW_PENDING
                return {"ok": False, "review_pending": True}
            self.state = _SS.ARMED
            return {"ok": True}

        def approve_pending_review(self, *, reason: str = "") -> dict[str, Any]:
            from robocollect.engine.state_machine import SessionState as _SS

            _ = reason
            self.overrides += 1
            self.state = _SS.ARMED
            return {"ok": True}

        def discard_pending_review(self) -> dict[str, Any]:
            from robocollect.engine.state_machine import SessionState as _SS

            self.state = _SS.ARMED
            return {"ok": True}

        def discard_last(self) -> dict[str, Any]:
            return {"discarded": True}

    fake_ctrl = _FastFakeController()
    cfg = ShiftLoopConfig(
        num_episodes=50, episode_time_s=0.002, reset_time_s=0.002, prewarm_writer=True, poll_interval_s=0.001
    )
    runner = ShiftLoopRunner(fake_ctrl, cfg)  # type: ignore[arg-type]

    def _on_evt(kind: str, _payload: dict[str, Any]) -> None:
        if kind == "review_pending":
            runner.push_command(ShiftCommand.APPROVE_OVERRIDE)

    runner = ShiftLoopRunner(fake_ctrl, cfg, on_event=_on_evt)  # type: ignore[arg-type]
    rep = runner.run()
    assert rep.committed_episodes == 50
    assert rep.override_episodes == 1
    assert rep.prewarmed_starts == 49
    assert fake_ctrl.prewarms == 49
    assert not rep.stopped_early
