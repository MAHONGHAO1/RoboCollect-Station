"""FastAPI REST & WebSocket contract tests plus in-process DatasetSink coverage."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from robocollect.adapters.synthetic import SyntheticRigAdapter
from robocollect.sinks.lerobot_v21_meta import build_info_json
from robocollect.sinks.lerobot_v21_sink import LeRobotV21Sink
from robocollect.sinks.protocol import SinkJobConfig
from robocollect.sinks.video_encoder import CameraEncoder, RunningImageStats
from robocollect.web.app import create_app


def test_web_api_full_lifecycle_and_security(tmp_path: Path) -> None:
    app = create_app(output_dir=tmp_path / "web_session", fps=30, width=160, height=120)
    with TestClient(app) as client:
        h = client.get("/api/health")
        assert h.status_code == 200
        assert h.json()["scope"] == "loopback"

        root_html = client.get("/")
        assert root_html.status_code == 200

        adapters = client.get("/api/adapters")
        assert adapters.status_code == 200
        assert any(a["adapter_id"] == "synthetic" for a in adapters.json())

        sinks = client.get("/api/sinks")
        assert sinks.status_code == 200
        assert any(s["sink_id"] == "lerobot_v21" for s in sinks.json())

        assert client.post("/api/config", json={"output_dir": "../escape"}).status_code == 400
        assert client.post("/api/config", json={"output_dir": "\\\\evil\\share"}).status_code == 400

        blocked = client.post("/api/recording/start", json={"task_prompt": "unarmed"})
        assert blocked.status_code == 409

        pf = client.post("/api/preflight")
        assert pf.status_code == 200
        assert pf.json()["preflight"]["passed"] is True
        assert pf.json()["state"] == "ARMED"

        assert client.post("/api/config", json={"task_prompt": "web_demo_task"}).status_code == 200
        assert client.post("/api/control", json={"dx": 0.5, "dy": -0.25}).status_code == 200

        st = client.post("/api/recording/start", json={"task_prompt": "web_demo_task"})
        assert st.status_code == 200
        assert st.json()["episode_index"] == 0

        with client.websocket_connect("/ws/telemetry") as ws:
            msg = ws.receive_json()
            assert msg["type"] == "telemetry"
            assert msg["state"] in ("RECORDING", "DEGRADED")
            assert "frames" in msg and len(msg["frames"]) == 2
            ws.send_json({"paused": True})
            ws.send_json(
                {"paused": False, "include_video": False, "control": {"dx": 0.1, "dy": 0.0}}
            )

        time.sleep(0.55)
        stop = client.post("/api/recording/stop")
        assert stop.status_code == 200
        assert stop.json()["ok"] is True

        handoff = client.post("/api/handoff/robodata")
        assert handoff.status_code == 200
        handoff_json = handoff.json()
        assert "open_command" in handoff_json
        if handoff_json.get("robodata_installed"):
            assert handoff_json["passed"] is True
            assert handoff_json["issues_count"] == 0

        assert (
            client.post("/api/recording/start", json={"task_prompt": "kill_test"}).status_code
            == 200
        )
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

        disc = client.post("/api/recording/discard-last")
        assert disc.status_code == 200
        assert disc.json()["discarded"] is True

        ch = client.post("/api/chaos", json={"c2_slow_disk_ms": 40.0, "c5_timestamp_spike": True})
        assert ch.status_code == 200
        assert ch.json()["chaos"]["c2_slow_disk_ms"] == 40.0


def test_lerobot_v21_sink_and_encoder_in_process(tmp_path: Path) -> None:
    """Exercise LeRobotV21Sink + CameraEncoder + RunningImageStats deterministically in-process."""
    adapter = SyntheticRigAdapter(fps=30, width=96, height=64)
    adapter.open()
    sink = LeRobotV21Sink()
    ds_root = tmp_path / "inproc_ds"
    try:
        info = adapter.info()
        img_stats = RunningImageStats()
        assert img_stats.finalize()["count"] == [0]

        enc = CameraEncoder(tmp_path / "standalone.mp4", 96, 64, 30)
        for idx in range(3):
            step = adapter.read_step(idx, idx / 30.0)
            enc.write_frame(step.images["observation.images.cam_top"])
            img_stats.update(step.images["observation.images.cam_top"])
        enc.close()
        assert enc.frames_written == 3

        alloc = sink.next_allocation(ds_root, "inproc_task")
        staging = ds_root / ".robocollect_staging" / "run_inproc_0"
        job = SinkJobConfig(
            sink_id=sink.sink_id,
            run_id="run_inproc_0",
            dataset_root=str(ds_root),
            staging_dir=str(staging),
            adapter_info=info,
            allocation=alloc,
            task_prompt="inproc_task",
        )
        staged = sink.open_staging(job)
        for idx in range(5):
            step = adapter.read_step(idx, idx / 30.0)
            staged.write_step(step.timestamp_s, step.state, step.action, step.images)
        payload = staged.finalize_staging()
        receipt = sink.commit_staged(ds_root, staging, job, payload)
        assert receipt["episode_index"] == 0
        assert receipt["length"] == 5
        assert len(sink.list_episodes(ds_root)) == 1

        meta = build_info_json(adapter_info=info, total_episodes=1, total_frames=5, total_tasks=1)
        assert meta["codebase_version"] == "v2.1"

        assert sink.discard_last(ds_root)["discarded"] is True
        assert sink.discard_last(ds_root)["discarded"] is False
    finally:
        adapter.close()
