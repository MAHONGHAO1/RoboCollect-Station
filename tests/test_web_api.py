"""FastAPI REST & WebSocket contract tests plus direct helper unit coverage."""

from __future__ import annotations

from pathlib import Path
import time

from fastapi.testclient import TestClient
import numpy as np

from robocollect.adapters.synthetic import SyntheticRigAdapter
from robocollect.engine.lerobot_v21 import (
    build_info_json,
    compute_episode_stats,
    discard_last_episode,
)
from robocollect.engine.writer_worker import _CameraEncoder, _RunningImageStats, _write_parquet
from robocollect.web.app import create_app


def test_web_api_full_lifecycle_and_security(tmp_path: Path) -> None:
    app = create_app(output_dir=tmp_path / "web_session", fps=30, width=160, height=120)
    with TestClient(app) as client:
        # Health & adapters are pure read-only GETs
        h = client.get("/api/health")
        assert h.status_code == 200
        assert h.json()["scope"] == "loopback"

        root_html = client.get("/")
        assert root_html.status_code == 200

        adapters = client.get("/api/adapters")
        assert adapters.status_code == 200
        assert any(a["adapter_id"] == "synthetic" for a in adapters.json())

        # Path traversal & UNC paths must be rejected with 400
        assert client.post("/api/config", json={"output_dir": "../escape"}).status_code == 400
        assert client.post("/api/config", json={"output_dir": "\\\\evil\\share"}).status_code == 400

        # Start before preflight must fail closed with 409
        blocked = client.post("/api/recording/start", json={"task_prompt": "unarmed"})
        assert blocked.status_code == 409

        # Run preflight -> ARMED
        pf = client.post("/api/preflight")
        assert pf.status_code == 200
        assert pf.json()["preflight"]["passed"] is True
        assert pf.json()["state"] == "ARMED"

        # Update task & control input
        assert client.post("/api/config", json={"task_prompt": "web_demo_task"}).status_code == 200
        assert client.post("/api/control", json={"dx": 0.5, "dy": -0.25}).status_code == 200

        # Record episode 0 cleanly
        st = client.post("/api/recording/start", json={"task_prompt": "web_demo_task"})
        assert st.status_code == 200
        assert st.json()["episode_index"] == 0

        # WebSocket telemetry & on-demand preview frames
        with client.websocket_connect("/ws/telemetry") as ws:
            msg = ws.receive_json()
            assert msg["type"] == "telemetry"
            assert msg["state"] in ("RECORDING", "DEGRADED")
            assert "frames" in msg and len(msg["frames"]) == 2
            ws.send_json({"paused": True})
            ws.send_json({"paused": False, "include_video": False, "control": {"dx": 0.1, "dy": 0.0}})

        time.sleep(0.55)
        stop = client.post("/api/recording/stop")
        assert stop.status_code == 200
        assert stop.json()["ok"] is True

        # Live RoboData handoff endpoint
        handoff = client.post("/api/handoff/robodata")
        assert handoff.status_code == 200
        handoff_json = handoff.json()
        assert "open_command" in handoff_json
        if handoff_json.get("robodata_installed"):
            assert handoff_json["passed"] is True
            assert handoff_json["issues_count"] == 0

        # Live C3 writer kill & recovery via HTTP
        assert client.post("/api/recording/start", json={"task_prompt": "kill_test"}).status_code == 200
        time.sleep(0.25)
        killed = client.post("/api/chaos/kill-writer")
        assert killed.status_code == 200
        assert killed.json()["killed"] is True

        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            if client.get("/api/state").json()["state"] == "QUARANTINED":
                break
            time.sleep(0.05)
        assert client.get("/api/state").json()["state"] == "QUARANTINED"

        rec = client.post("/api/recovery")
        assert rec.status_code == 200
        assert rec.json()["recovered_count"] >= 1
        assert client.get("/api/state").json()["state"] == "IDLE"

        # Discard episode 0 cleanly
        disc = client.post("/api/recording/discard-last")
        assert disc.status_code == 200
        assert disc.json()["discarded"] is True

        # Chaos toggle endpoint
        ch = client.post("/api/chaos", json={"c2_slow_disk_ms": 40.0, "c5_timestamp_spike": True})
        assert ch.status_code == 200
        assert ch.json()["chaos"]["c2_slow_disk_ms"] == 40.0


def test_writer_helpers_and_lerobot_stats_in_process(tmp_path: Path) -> None:
    """Directly exercise pure encoding/parquet/stats helpers in parent process for deterministic coverage."""
    adapter = SyntheticRigAdapter(fps=30, width=96, height=64)
    adapter.open()
    try:
        info = adapter.info()
        img_stats = _RunningImageStats()
        empty = img_stats.finalize()
        assert empty["count"] == [0]

        enc = _CameraEncoder(tmp_path / "test.mp4", 96, 64, 30)
        states, actions, timestamps = [], [], []
        for idx in range(5):
            step = adapter.read_step(idx, idx / 30.0)
            rgb = step.images["observation.images.cam_top"]
            enc.write_frame(rgb)
            img_stats.update(rgb)
            states.append(step.state)
            actions.append(step.action)
            timestamps.append(step.timestamp_s)
        enc.close()
        assert enc.frames_written == 5

        s_arr, a_arr, t_arr, f_arr, g_arr, task_arr = _write_parquet(
            tmp_path / "ep.parquet",
            episode_index=0,
            global_index_start=0,
            task_index=0,
            timestamps=timestamps,
            states=states,
            actions=actions,
        )
        ep_stats = compute_episode_stats(
            episode_index=0,
            states=s_arr,
            actions=a_arr,
            timestamps=t_arr,
            frame_indices=f_arr,
            global_indices=g_arr,
            task_indices=task_arr,
            camera_channel_stats={"observation.images.cam_top": img_stats.finalize()},
        )
        assert ep_stats["episode_index"] == 0
        assert ep_stats["stats"]["action"]["count"] == [5]

        meta = build_info_json(adapter_info=info, total_episodes=1, total_frames=5, total_tasks=1)
        assert meta["codebase_version"] == "v2.1"
        assert discard_last_episode(tmp_path / "empty_ds")["discarded"] is False
    finally:
        adapter.close()
