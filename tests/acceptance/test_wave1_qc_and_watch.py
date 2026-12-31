"""Locked Wave 1 acceptance tests: 1s pure-NumPy QC, 3-tier coverage, Watch Mode, REVIEW_PENDING."""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

import av
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
from fastapi.testclient import TestClient

from robocollect.adapters.protocol import AdapterInfo, CameraSpec, CapturedStep, HardwareAdapter
from robocollect.adapters.registry import ADAPTER_REGISTRY
from robocollect.cli import main as cli_main
from robocollect.engine.session import EdgeSessionController
from robocollect.engine.state_machine import SessionState
from robocollect.qc import DeskBounds, EpisodeQCEngine, EpisodeSample, QCThresholds
from robocollect.verify import verify_dataset
from robocollect.watch import CompanionWatchController, detect_watch_format
from robocollect.web.app import create_app


def _make_textured_rgb(h: int = 240, w: int = 320, shift: int = 0) -> np.ndarray:
    yy, xx = np.mgrid[0:h, 0:w]
    r = ((xx * 3 + shift * 7) % 200 + 35).astype(np.uint8)
    g = ((yy * 5 + shift * 5) % 190 + 40).astype(np.uint8)
    b = (((xx ^ yy) * 2 + shift * 9) % 180 + 45).astype(np.uint8)
    return np.stack([r, g, b], axis=-1)


def _make_smooth_sample(
    ep_idx: int = 0,
    *,
    n: int = 45,
    fps: int = 30,
    robot_type: str = "so101_follower",
    joint_names: tuple[str, ...] = (
        "shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper",
    ),
    pan_offset: float = 0.0,
    direction: float = 1.0,
    h: int = 120,
    w: int = 160,
) -> EpisodeSample:
    t = np.arange(n, dtype=np.float64) / float(fps)
    s = np.zeros((n, len(joint_names)), dtype=np.float32)
    prog = np.linspace(0.0, 1.0, n)
    s[:, 0] = (pan_offset + direction * 0.45 * prog).astype(np.float32)
    s[:, 1] = (0.3 + direction * 0.35 * np.sin(np.pi * prog)).astype(np.float32)
    s[:, 2] = (-0.5 + 0.25 * prog).astype(np.float32)
    if s.shape[1] >= 4:
        s[:, 3] = (0.2 * np.cos(np.pi * prog)).astype(np.float32)
    if s.shape[1] >= 6:
        s[:, -1] = (prog > 0.5).astype(np.float32)
    frames = [_make_textured_rgb(h, w, shift=i) for i in range(8)]
    return EpisodeSample(
        episode_index=ep_idx,
        task="pick_cup",
        fps=fps,
        timestamps_s=t,
        state=s,
        action=s.copy(),
        joint_names=joint_names,
        sampled_frames={"observation.images.cam_top": frames, "observation.images.cam_wrist": frames},
        camera_keys=("observation.images.cam_top", "observation.images.cam_wrist"),
        robot_type=robot_type,
    )


def _write_mp4(path: Path, frames: list[np.ndarray], fps: int = 30) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    h, w = frames[0].shape[:2]
    with av.open(str(path), mode="w") as container:
        stream = container.add_stream("h264", rate=fps)
        stream.width = w
        stream.height = h
        stream.pix_fmt = "yuv420p"
        for f in frames:
            vf = av.VideoFrame.from_ndarray(f, format="rgb24")
            for pkt in stream.encode(vf):
                container.mux(pkt)
        for pkt in stream.encode():
            container.mux(pkt)


def _write_v21_episode(root: Path, sample: EpisodeSample, *, write_video: bool = True) -> None:
    (root / "meta").mkdir(parents=True, exist_ok=True)
    (root / "data" / "chunk-000").mkdir(parents=True, exist_ok=True)
    n = sample.state.shape[0]
    pq_path = root / "data" / "chunk-000" / f"episode_{sample.episode_index:06d}.parquet"
    tbl = pa.table(
        {
            "episode_index": [sample.episode_index] * n,
            "frame_index": list(range(n)),
            "timestamp": sample.timestamps_s.tolist(),
            "observation.state": sample.state.tolist(),
            "action": sample.action.tolist(),
        }
    )
    pq.write_table(tbl, pq_path)
    cam_feats: dict[str, Any] = {}
    if write_video:
        for cam, frs in sample.sampled_frames.items():
            vp = root / "videos" / "chunk-000" / cam / f"episode_{sample.episode_index:06d}.mp4"
            _write_mp4(vp, frs, fps=sample.fps)
            cam_feats[cam] = {"dtype": "video", "shape": [frs[0].shape[0], frs[0].shape[1], 3]}
    info = {
        "codebase_version": "v2.1",
        "robot_type": sample.robot_type,
        "fps": sample.fps,
        "features": {
            "observation.state": {"dtype": "float32", "names": list(sample.joint_names)},
            **cam_feats,
        },
    }
    (root / "meta" / "info.json").write_text(json.dumps(info), encoding="utf-8")
    with (root / "meta" / "episodes.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"episode_index": sample.episode_index, "tasks": [sample.task], "length": n}) + "\n")


def _tree_digest(root: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            out[rel] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def test_qc_zero_robodata_dependency_speed_recall_and_fp_rate(tmp_path: Path) -> None:
    """Acceptance: <=1.0s P95 on 640x480 dual-cam, >=95% defect recall, <=5% clean red FP."""
    engine = EpisodeQCEngine(
        state_dir=tmp_path / "qc_state",
        ledger_path=tmp_path / "qc_ledger.jsonl",
    )
    assert "robodata" not in sys.modules

    # 20 clean 640x480 dual-cam episodes -> measure P95 latency and false-red rate
    latencies_ms: list[float] = []
    clean_red = 0
    for i in range(20):
        s = _make_smooth_sample(i, pan_offset=-0.3 + 0.03 * i, h=480, w=640)
        rep, _ = engine.evaluate(s)
        latencies_ms.append(rep.elapsed_ms)
        if rep.light == "red":
            clean_red += 1
    p95_ms = float(np.percentile(latencies_ms, 95))
    assert p95_ms <= 1000.0, f"P95 QC latency {p95_ms:.1f}ms exceeded 1000ms budget"
    assert clean_red / 20.0 <= 0.05, f"Clean false-red rate {clean_red}/20 > 5%"

    # 10 distinct defect archetypes covering Checks 1-5 -> recall >= 95%
    defects: list[EpisodeSample] = []

    # 1) Too short
    defects.append(_make_smooth_sample(100, n=5))
    # 2) Timestamp drift
    s_drift = _make_smooth_sample(101)
    s_drift.timestamps_s[20:] += 0.45
    defects.append(s_drift)
    # 3) Frame drops exceeded
    s_drop = _make_smooth_sample(102)
    s_drop.sync_audit = {"captured_frames": 45, "dropped_frames": 5, "max_gap": 3}
    defects.append(s_drop)
    # 4) Sensor spike
    s_spike = _make_smooth_sample(103)
    s_spike.state[15, 0] += 3.5
    defects.append(s_spike)
    # 5) Joint stall
    s_stall = _make_smooth_sample(104)
    s_stall.state[:, :] = 0.1
    defects.append(s_stall)
    # 6) Black frame
    s_black = _make_smooth_sample(105)
    s_black.sampled_frames["observation.images.cam_wrist"][3] = np.zeros((120, 160, 3), dtype=np.uint8)
    defects.append(s_black)
    # 7) Frozen camera while moving
    s_frozen = _make_smooth_sample(106)
    still = _make_textured_rgb(120, 160, shift=0)
    s_frozen.sampled_frames["observation.images.cam_top"] = [still.copy() for _ in range(8)]
    defects.append(s_frozen)
    # 8) Blurred camera
    s_blur = _make_smooth_sample(107)
    flat_gray = np.full((120, 160, 3), 120, dtype=np.uint8)
    s_blur.sampled_frames["observation.images.cam_top"] = [flat_gray.copy() for _ in range(8)]
    defects.append(s_blur)
    # 9) Excessive idle
    s_idle = _make_smooth_sample(108, n=60)
    s_idle.state[:45, :] = s_idle.state[0, :]
    defects.append(s_idle)
    # 10) Severe jitter
    s_jit = _make_smooth_sample(109, n=50)
    osc = np.array([((-1) ** k) * 0.25 for k in range(50)], dtype=np.float32)
    s_jit.state[:, 0] += osc
    defects.append(s_jit)

    detected = 0
    for d_sample in defects:
        rep, _ = engine.evaluate(d_sample, update_coverage=False)
        if rep.light in ("red", "yellow"):
            detected += 1
    assert detected / float(len(defects)) >= 0.95


def test_three_tier_desk_coverage_and_action_conflict(tmp_path: Path) -> None:
    """Acceptance: explicit_xy -> builtin_fk -> polar/desk_calibrated + conflict alert."""
    # Tier 1: explicit XY
    eng_xy = EpisodeQCEngine(state_dir=tmp_path / "xy")
    s_xy = _make_smooth_sample(
        0,
        robot_type="generic_eef",
        joint_names=("eef_pos_x", "eef_pos_y", "eef_pos_z", "gripper"),
    )
    _, cov_xy = eng_xy.evaluate(s_xy)
    assert cov_xy.mode == "explicit_xy"
    assert cov_xy.active_cells > 0

    # Tier 2: SO-101 built-in FK + opposing action conflict
    eng_fk = EpisodeQCEngine(state_dir=tmp_path / "fk")
    s_fwd = _make_smooth_sample(0, direction=1.0, pan_offset=0.0)
    rep0, cov_fk0 = eng_fk.evaluate(s_fwd)
    assert cov_fk0.mode == "builtin_fk"
    assert rep0.conflict_with == []

    s_rev = _make_smooth_sample(1, direction=1.0, pan_offset=0.0)
    s_rev.state = s_fwd.state[::-1].copy()
    s_rev.action = s_rev.state.copy()
    rep1, _ = eng_fk.evaluate(s_rev)
    assert 0 in rep1.conflict_with
    assert any(f.rule_id == "action_conflict" for f in rep1.findings)

    # Tier 3: Unknown arm -> polar_sector -> 4-corner desk_calibrated
    eng_u = EpisodeQCEngine(state_dir=tmp_path / "unknown")
    s_u = _make_smooth_sample(0, robot_type="mystery_arm", joint_names=("m0", "m1", "m2", "m3"))
    _, cov_p = eng_u.evaluate(s_u)
    assert cov_p.mode == "polar_sector"

    eng_u.coverage.set_desk_bounds(
        DeskBounds((-0.6, -0.6), (0.6, -0.6), (-0.6, 0.6), (0.6, 0.6))
    )
    _, cov_cal = eng_u.evaluate(_make_smooth_sample(1, robot_type="mystery_arm", joint_names=("m0", "m1", "m2", "m3")))
    assert cov_cal.mode == "desk_calibrated"


def test_companion_watch_50_episodes_v21_v30_half_written_and_strictly_readonly(tmp_path: Path) -> None:
    """Acceptance: 50 episodes across v2.1 & v3.0 + half-written files -> 0 crashes, 0 bytes changed."""
    v21_dir = tmp_path / "watched_v21"
    state_dir = tmp_path / "external_watch_state"
    watcher = CompanionWatchController(v21_dir, state_dir=state_dir, stable_ms=0.0)

    # Write 50 real v2.1 episodes incrementally + inject a half-written corrupt file mid-run
    for idx in range(50):
        s = _make_smooth_sample(idx, n=24, pan_offset=-0.4 + 0.015 * idx)
        if idx in (10, 25):
            s.state[8, 0] += 4.0  # Real spike defect
        _write_v21_episode(v21_dir, s, write_video=(idx < 3))
        if idx == 15:
            partial = v21_dir / "data" / "chunk-000" / "episode_000999.parquet"
            partial.write_bytes(b"PAR1_TRUNCATED_HALF_WRITTEN")
        watcher.poll_once()

    # Remove half-written leftover so we can verify zero mutation of watched_v21 across final poll
    (v21_dir / "data" / "chunk-000" / "episode_000999.parquet").unlink()
    before = _tree_digest(v21_dir)
    watcher.poll_once()
    after = _tree_digest(v21_dir)
    assert before == after, "Companion Watch mutated the watched dataset directory!"

    snap = watcher.snapshot()
    assert snap["detected_format"] == "lerobot_v21"
    assert snap["read_only"] is True
    total_eval = snap["counts"]["green"] + snap["counts"]["yellow"] + snap["counts"]["red"]
    assert total_eval == 50
    assert snap["counts"]["red"] >= 2

    # LeRobot v3.0 multi-episode chunked parquet + open-footer tolerance
    v30_dir = tmp_path / "watched_v30"
    (v30_dir / "meta" / "episodes").mkdir(parents=True, exist_ok=True)
    (v30_dir / "data" / "chunk-000").mkdir(parents=True, exist_ok=True)
    (v30_dir / "meta" / "info.json").write_text(
        json.dumps({"codebase_version": "v3.0", "fps": 30, "robot_type": "so101_follower"}),
        encoding="utf-8",
    )
    # Truncated chunk first -> must NOT crash, reports awaiting_flush
    (v30_dir / "data" / "chunk-000" / "file-000.parquet").write_bytes(b"PAR1_OPEN_FOOTER")
    assert detect_watch_format(v30_dir) == "lerobot_v30"
    w30 = CompanionWatchController(v30_dir, state_dir=tmp_path / "state_v30", stable_ms=0.0)
    assert w30.poll_once() == []
    assert w30.snapshot()["watcher_status"] == "awaiting_flush"

    # Now write valid 2-episode chunk -> evaluates both cleanly without mutating v30_dir
    s0, s1 = _make_smooth_sample(0, n=24), _make_smooth_sample(1, n=24, pan_offset=0.25)
    tbl = pa.table(
        {
            "episode_index": [0] * 24 + [1] * 24,
            "timestamp": [*s0.timestamps_s.tolist(), *s1.timestamps_s.tolist()],
            "observation.state": [*s0.state.tolist(), *s1.state.tolist()],
            "action": [*s0.action.tolist(), *s1.action.tolist()],
        }
    )
    pq.write_table(tbl, v30_dir / "data" / "chunk-000" / "file-000.parquet")
    before30 = _tree_digest(v30_dir)
    reps30 = w30.poll_once()
    assert len(reps30) == 2
    assert _tree_digest(v30_dir) == before30

    # CLI headless --once smoke + Watch FastAPI routes
    rc = cli_main(["watch", str(v30_dir), "--once", "--json", "--state-dir", str(tmp_path / "cli_st")])
    assert rc == 0

    app = create_app(ui_mode="watch", watch_dir=v30_dir, watch_state_dir=tmp_path / "web_st")
    with TestClient(app) as client:
        assert client.get("/api/health").json()["ui_mode"] == "watch"
        assert client.post("/api/watch/poll").status_code == 200
        assert client.post(
            "/api/watch/calibrate-corners",
            json={"front_left": [-1, 1], "front_right": [1, 1], "back_left": [-1, -1], "back_right": [1, -1]},
        ).status_code == 200
        assert client.post("/api/watch/reset-coverage", json={}).status_code == 200
        with client.websocket_connect("/ws/watch") as ws:
            pkt = ws.receive_json()
            assert pkt["type"] == "watch_state"
            assert pkt["read_only"] is True


class _BlackFrameTestAdapter(HardwareAdapter):
    """Deterministic faulty adapter emitting pitch-black camera frames to trigger RED gate."""

    def info(self) -> AdapterInfo:
        return AdapterInfo(
            adapter_id="_test_black_fault",
            label="Test Black Fault",
            robot_type="so101_follower",
            fps=30,
            state_dim=6,
            action_dim=6,
            joint_names=("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll", "gripper"),
            cameras=(CameraSpec("observation.images.cam_top", 160, 120, 30),),
            mode="synthetic",
        )

    def open(self) -> None:
        return None

    def close(self) -> None:
        return None

    def probe(self) -> dict[str, Any]:
        return {"ok": True, "adapter_id": "_test_black_fault"}

    def read_step(self, step_index: int, elapsed_s: float) -> CapturedStep:
        val = np.full(6, 0.1 * np.sin(elapsed_s * 3.0), dtype=np.float32)
        return CapturedStep(
            seq=step_index,
            timestamp_s=round(elapsed_s, 6),
            monotonic_ns=time.perf_counter_ns(),
            state=val,
            action=val.copy(),
            images={"observation.images.cam_top": np.zeros((120, 160, 3), dtype=np.uint8)},
            camera_status={"observation.images.cam_top": "ok"},
        )


def test_managed_red_light_review_pending_discard_override_and_crash_recovery(tmp_path: Path) -> None:
    """Acceptance: RED holds in REVIEW_PENDING; tests discard, audited override, and startup recovery."""
    ADAPTER_REGISTRY.register(
        "_test_black_fault",
        factory=lambda *_args, **_kw: _BlackFrameTestAdapter(),
        descriptor=lambda *_args, **_kw: _BlackFrameTestAdapter().info(),
    )
    ds = tmp_path / "managed_gate_ds"
    app = create_app(output_dir=ds, adapter_id="_test_black_fault", fps=30, width=160, height=120)
    with TestClient(app) as client:
        assert client.get("/api/health").json()["ui_mode"] == "station"
        assert client.post("/api/preflight").json()["state"] == "ARMED"

        # 1) Record red-light episode -> pauses in REVIEW_PENDING (0 committed episodes)
        assert client.post("/api/recording/start", json={"task_prompt": "gate_test"}).status_code == 200
        time.sleep(0.55)
        stop1 = client.post("/api/recording/stop").json()
        assert stop1["review_pending"] is True
        assert stop1["state"] == "REVIEW_PENDING"
        assert client.get("/api/state").json()["episodes"] == []

        # 2) Discard pending -> returns ARMED, dataset remains clean with 0 episodes
        disc = client.post("/api/recording/review/discard").json()
        assert disc["discarded"] is True
        assert disc["state"] == "ARMED"
        assert client.get("/api/state").json()["episodes"] == []

        # 3) Record second red-light episode -> Force approve with audit reason -> committed!
        assert client.post("/api/recording/start", json={"task_prompt": "gate_test"}).status_code == 200
        time.sleep(0.55)
        stop2 = client.post("/api/recording/stop").json()
        assert stop2["review_pending"] is True

        appr = client.post(
            "/api/recording/review/approve", json={"reason": "dark_room_intentional"}
        ).json()
        assert appr["approved_override"] is True
        assert appr["qc_report"]["forced_override"] is True
        assert appr["qc_report"]["override_reason"] == "dark_room_intentional"
        assert len(client.get("/api/state").json()["episodes"]) == 1
        assert verify_dataset(ds).ok is True

        # 4) Record third red-light episode -> leave in REVIEW_PENDING & simulate power loss restart
        assert client.post("/api/recording/start", json={"task_prompt": "gate_test"}).status_code == 200
        time.sleep(0.55)
        assert client.post("/api/recording/stop").json()["state"] == "REVIEW_PENDING"

    # Restart a fresh controller on same ds -> startup recovery quarantines pending run, keeps ep 0 intact
    ctrl2 = EdgeSessionController(output_dir=ds, adapter_id="_test_black_fault", fps=30, width=160, height=120)
    try:
        assert ctrl2.state == SessionState.IDLE
        assert len(ctrl2.snapshot()["episodes"]) == 1
        assert verify_dataset(ds).ok is True
    finally:
        ctrl2.shutdown()
        ADAPTER_REGISTRY.unregister("_test_black_fault")
