<!-- Copywriting note: Lead with strengths and measured numbers. State scope once, in the closing 'Where it fits' section. Do not use self-labels like honest/candid/坦诚/老实/不宣称. -->
# RoboCollect Station

**Don't spend an afternoon teleoperating a robot only to discover a slow disk blew up memory, cameras silently dropped frames, or a late crash corrupted the whole LeRobot dataset.**

[简体中文（默认）](README.md) | **English** | [Architecture Guide](docs/ARCHITECTURE.md) | [Quality Contract](CONSTRAINTS.md)

[![CI](https://github.com/MAHONGHAO1/RoboCollect-Station/actions/workflows/tests.yml/badge.svg)](https://github.com/MAHONGHAO1/RoboCollect-Station/actions/workflows/tests.yml)
[![Python 3.10–3.12](https://img.shields.io/badge/python-3.10--3.12-blue.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![MCP Ready](https://img.shields.io/badge/MCP-8%20Tools%20%7C%20stdio%20%2B%20--attach-4338ca.svg)](#-4-ai-agent-native-control-plane-dual-mcp)
[![Sister Project](https://img.shields.io/badge/Downstream-RoboData%20Workbench%20v2.6-059669.svg)](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform)
[![Interactive Sandbox](https://img.shields.io/badge/Live%20Demo-GitHub%20Pages%203D-0ea5e9.svg)](https://mahonghao1.github.io/RoboCollect-Station/)

I built **RoboCollect Station (`v0.4.1`)** from scratch as an open-source, process-isolated edge data collection control plane that shares a unified obsidian workstation design system (grounded in Rerun.io / Foxglove / Linear) with my downstream sister project **[RoboData Workbench](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform)** (`robodata-workbench==2.6.1` on PyPI): **multi-stream time sync & hand-eye calibration → reliable edge recording (`LeRobot v2.1` + sidecars) → read-only quality inspection, 3D frustum review, and `LeRobot v3.0` export**.

The community already has friendly hardware calibration & teleop wizards (`huggingface/leLab`, `phosphobot`). Where real collection sessions actually break is the **edge reliability layer**: missing preflight checks, slow-disk OOMs when video encoding shares the capture process, silent camera dropouts, and half-written metadata corrupting previously committed episodes after a crash. RoboCollect Station tackles that layer directly—and you can exercise every single failure mode and recovery path on your laptop in 3 minutes with zero robot hardware via **three real DeepMind `mujoco_menagerie` robotic arms (Franka Emika Panda / SO-ARM100 / ALOHA 2 Bimanual)** paired with a live **Three.js 3D Digital Twin, draggable 3D IK target orb, and WebGamepad teleoperation**.

![RoboCollect Station v0.4.0 Live Demo: Franka Panda 3D MuJoCo -> RoboData 0 Issues -> ALOHA 2 3-Cam Bimanual -> C3 SIGKILL Quarantine & Recovery](docs/assets/robocollect-cockpit-demo.gif)
*14-second real browser capture: Franka Emika Panda (7-DOF + `cam_front` + Eye-in-Hand `cam_wrist`) with live Three.js 3D twin → 8-point preflight green (including time sync & spatial calibration readiness) → isolated `LeRobot v2.1` recording with `meta/calibration.json` + `meta/sync_audit.jsonl` sidecars → 1-click live `RoboData` check (`0 issues`) → hot-switch to 14-DOF ALOHA 2 3-camera bimanual → inject C3 `SIGKILL` (`QUARANTINED`) → 1-click quarantine recovery leaving Episode 0 100% intact.*

> **New in v0.4.1 — Multi-Stream Time Sync & Hand-Eye Spatial Calibration Suite**:
> - **Dual-Threshold Soft-Alignment Sync Engine**: `ApproximateTimeSynchronizer` + multi-camera async USB threads; `<= 15 ms` ideal, `15–80 ms` retains frames with `DEGRADED` flag and per-episode `meta/sync_audit.jsonl` audit logs for `RoboData`, `> 500 ms` stale camera alert.
> - **Eye-to-Hand & Eye-in-Hand (`AX=XB`) Spatial Calibration**: Simulation exports exact MuJoCo ground-truth `meta/calibration.json` (`0.00 px`) with 1-click **Virtual ChArUco Self-Verification** via Cockpit UI or MCP (`1.82 mm / 0.10°` Eye-to-Hand, `0.47 mm / 0.14°` Eye-in-Hand `AX=XB`); real hardware gets printable ChArUco PNG + reusable station profiles in `~/.robocollect/calibrations/`.
> - **8-Point Preflight & 3D Camera Frustums**: Adds `time_sync_health` + `spatial_calibration_ready` (with optional **Strict Calib & Sync Gate** `HTTP 409` block) and live cyan/amber 3D camera frustum wireframes in the Three.js digital twin.

```bash
# 3-minute zero-hardware demo (lean install, no heavy sim/CV deps forced)
pip install "robocollect-station[web]"
robocollect serve                             # opens http://127.0.0.1:8764 Dark Workstation

# Add 3-robot MuJoCo CAD physics (Franka Panda / SO-ARM100 / ALOHA 2) + official MCP Server
pip install "robocollect-station[web,sim,mcp]"
robocollect mcp                               # connect Claude Desktop / Cursor / Antigravity
```

<details>
<summary>Layered optional extras, headless CLI verification, and desktop launchers</summary>

Core CLI depends only on `numpy`, `pyarrow`, `av`, `pillow`, and `psutil` (verified daily on Python 3.10–3.12 with zero `fastapi`/`cv2`/`gymnasium`/`mcp` installed):

```bash
pip install robocollect-station                 # Core CLI: synthetic rig + verify-chaos + bench + record
pip install "robocollect-station[web]"          # + FastAPI & React 19 / uPlot Edge Cockpit
pip install "robocollect-station[web,camera]"   # + Local USB / laptop webcam adapter
pip install "robocollect-station[web,sim]"      # + 3-Robot MuJoCo CAD Engine (Franka Panda / SO-ARM100 / ALOHA 2) + Gymnasium
pip install "robocollect-station[mcp]"          # + Official MCP Server (stdio + --attach live cockpit proxy)
```

```bash
robocollect doctor --json
robocollect verify-chaos --json                                          # 6/6 deterministic chaos suite in ~8s
robocollect bench --duration 30 --fps 30 --width 640 --height 480        # 30s sustained dual-cam benchmark
robocollect record --adapter mujoco_arm --env-id franka_panda --duration 3 --output-dir ./demo_panda
```

</details>

---

## 1. Why Ad-Hoc Scripts and Teleop Wizards Break on Long Shifts

| Dimension | Ad-Hoc Python Scripts | ROS 2 `rosbag2` | `LeRobot CLI` / `leLab` / `phosphobot` | **RoboCollect Station (MIT)** |
| :--- | :--- | :--- | :--- | :--- |
| **Hardware Preflight Gate** | Manual eyeballing | None | Basic connection check | **8-point preflight bound to config fingerprint; backend enforces `HTTP 409`** |
| **Writer Isolation & OOM Guard** | Same process; OOMs on slow disk | Local buffer without explicit edge FSM | Focused on teleop onboarding | **Spawn-isolated writer subprocess + bounded 64-frame queue + explicit `DEGRADED`** |
| **Crash Recovery** | Corrupts committed dataset dir | Unfinalized `.mcap`/`.db3` risk | Metadata / video count drift | **Staging + `wal.json` atomic commit; crashes move to `.robocollect_quarantine/`** |
| **Fault Self-Verification** | None | Manual fault setup | No built-in chaos suite | **One-click `C1–C6` chaos sandbox + `verify-chaos` 6/6 + `bench` gate** |
| **Extensibility & Anti-Rot** | Spaghetti edits per robot | Tightly coupled to ROS | Tightly coupled to format/rig | **4 pluggable protocol layers (`entry_points`) + AST guards + all prod files `<=300` LOC** |
| **AI Agent Integration** | None | None | None | **Official `robocollect mcp` (8 tools + `--attach`) paired with `robodata mcp` (12 tools)** |

---

## 2. Four-Layer Pluggable Architecture

![RoboCollect Station × RoboData Workbench Architecture & Dual-MCP Pipeline](docs/assets/robocollect-architecture.png)

1. **Preflight Gate (`preflight/`)**: verifies adapter probe, sub-microsecond monotonic clock (`perf_counter_ns`), symlink-free writable directory, disk headroom, PyAV H.264 round-trip encoding, capture latency budget, multi-stream time sync, and spatial calibration readiness. Changing `task_prompt` preserves arming; changing hardware, MuJoCo env, FPS, or sink invalidates preflight automatically.
2. **Process-Isolated Atomic Writer (`engine/` + `sinks/`)**: main process handles constant-rate capture, explicit 7-state FSM, and telemetry; streaming PyAV H.264 `yuv420p` encoding, PyArrow Parquet, `meta/episodes_stats.jsonl`, and `sha256sums.json` run in a `spawn` child process writing exclusively to `.robocollect_staging/<run_id>/` before file-locked atomic commit.
3. **One-Click Chaos Sandbox (`faults/`)**: shared between UI and CI—`C1` camera dropout recovery, `C2` 80 ms/frame slow-disk bounded backpressure, `C3` hard `SIGKILL` on writer subprocess → `QUARANTINED`, `C4` preflight disk/encoder block, `C5` intentional `+0.45s` timestamp jump + joint spike for live RoboData QC verification, `C6` atomic discard-last rollback.
4. **Zero-Core-Edit Extensions (`examples/`)**: adapters and sinks register via `importlib.metadata.entry_points`; tested end-to-end across Windows `spawn` IPC in [custom_adapter_plugin.py](examples/custom_adapter_plugin.py) and [custom_jsonl_sink.py](examples/custom_jsonl_sink.py).
5. **Automated Anti-Rot Guardrails ([CONSTRAINTS.md](CONSTRAINTS.md))**: [test_architecture_constraints.py](tests/test_architecture_constraints.py) enforces `<= 300` LOC on every Python/TS production file, strict Ruff (`C901 <= 10`), strict `mypy` (56 files), `vulture` 0 dead code, AST layer direction, zero personal paths, and zero unapproved lint/type suppressions.

---

## 3. Verified 30-Second Benchmark & Real MuJoCo + RoboData Results

![RoboCollect Station v0.3.0 30-Second Sustained Benchmark](docs/assets/robocollect-bench-30s.png)

Measured on Windows 11 (Python 3.12.16, `robocollect bench --duration 30 --fps 30 --width 640 --height 480`, dual `640×480` RGB + 12-DOF):

| Metric | Before Cold-Start & Stats Optimization (10 s) | **`v0.3.0` 30 s Sustained** | Gate |
| :--- | ---: | ---: | :--- |
| Frames written / dropped | 275 / 25 | **901 / 0** | 0 drops |
| Achieved steady-state FPS | 27.49 Hz | **30.02 Hz** | 30.0 Hz |
| Max bounded queue depth (cap 64) | 64 (saturated) | **1** | < 64 |
| Step latency (P50 / P95 / P99) | 0.89 / 1.52 / 3.02 ms | **1.33 / 4.31 / 5.70 ms** | P99 < 33.3 ms |
| Parent RSS peak | 181.28 MB | **67.19 MB** | Bounded |
| Writer subprocess RSS peak (30 s growth) | 83.09 MB (+0.18 MB) | **86.68 MB (+0.18 MB)** | < 350 MB, flat |

- **3-Robot DeepMind `mujoco_menagerie` Multi-Camera Physics & DLS IK**: ships with **Franka Emika Panda** (7-DOF + gripper + `cam_front`/`cam_wrist` Eye-in-Hand, 0.9 mm DLS IK grasp precision), **SO-ARM100** (6-DOF desktop arm aligned with RoboData SO-101, 0.5 mm precision), and **ALOHA 2 Dual-Arm ViperX 300s** (14-DOF + 3 synced cameras: `cam_high`, `cam_left_wrist`, `cam_right_wrist`), complete with offline procedural MJCF fallback, interactive Three.js 3D IK target orb dragging (`Shift+drag` for Z), and WebGamepad teleoperation.
- **Full `v0.4.0` Verification Suite**: Ruff `0`, `mypy` (56 files) `0`, `vulture` `0`, Pytest **29/29 (>= 85% coverage)**, `verify-chaos` **6/6**, Frontend `tsc`/`knip` `0` + Vitest **6/6 (86.03% lines / 84.4% funcs >= 80%)**, Playwright real Chrome E2E **3/3 passed (0 console errors)** across Live Synthetic, Live MuJoCo + RoboData QC, and GitHub Pages 3D Sandbox.

---

## 4. AI Agent-Native Control Plane (Dual MCP)

Mount both **`robocollect mcp`** (8 domain tools) and **`robodata mcp`** (12 domain tools) in Claude Desktop, Cursor, or Antigravity:

```json
{
  "mcpServers": {
    "robocollect": { "command": "robocollect", "args": ["mcp"] },
    "robodata": { "command": "robodata", "args": ["mcp"] }
  }
}
```

> **Live Browser Co-Driving (`--attach`)**: run `robocollect serve` first, then pass `["mcp", "--attach", "http://127.0.0.1:8764"]` so every agent preflight, MuJoCo recording, C3 kill, and recovery streams live in your browser cockpit.

All tools carry MCP `ToolAnnotations` (`readOnlyHint` / `destructiveHint`), and destructive mutations (`kill_writer`, `discard_last`) enforce explicit `confirm=True`. Verified live over real `mcp.client.stdio.stdio_client`: `robocollect mcp` recorded 36 real MuJoCo `franka_panda` dual-cam frames (`cam_front` + `cam_wrist`) → `robodata mcp` confirmed `passed=True, mean_score=100.0, flagged=0`, extracted a 36-point 3D trajectory, and exported `LeRobot v3.0`.

---

## 5. Flagship Workstation Captures & Engineering Trade-Offs

**1. Franka Emika Panda (7-DOF) — Three.js 3D Digital Twin + Real MuJoCo Dual-Cam (`cam_front` + Eye-in-Hand `cam_wrist`) + Live `RoboData` 0-Issue Green Handoff**
![RoboCollect Station v0.4.0 Franka Panda Live](docs/assets/cockpit-panda-live.png)

**2. ALOHA 2 Dual-Arm ViperX 300s (14-DOF) — 3-Camera Synced Optics (`cam_high`, `cam_left_wrist`, `cam_right_wrist`) + Dual 3D Twin & 14-DOF Telemetry**
![RoboCollect Station v0.4.0 ALOHA 2 Bimanual](docs/assets/cockpit-aloha-bimanual.png)

**3. SO-ARM100 (6-DOF) English Workstation + Live C3 `SIGKILL` Quarantine Recovery Audit (`1 quarantined`, Episode 0 intact)**
![RoboCollect Station v0.4.0 SO-ARM100 English Workstation](docs/assets/cockpit-dark-en.png)

**4. GitHub Pages Zero-Install 3D Sandbox — Interactive Three.js PBR Arm + Draggable 3D IK Orb & C1–C6 Chaos Engine Directly in Your Browser**
![RoboCollect Station v0.4.0 GitHub Pages 3D Sandbox](docs/assets/pages-static-demo.png)

<details>
<summary>8 real systems bugs diagnosed and solved during testing (with source links)</summary>

| Real Issue Hit | Root Cause & Fix | Source |
| :--- | :--- | :--- |
| **Windows 15.6 ms clock ticks** | `time.monotonic_ns()` returned `0.0 ms` on 2 ms probes → switched to `time.perf_counter_ns()` | [preflight/checks.py](robocollect/preflight/checks.py) |
| **Cold-start queue saturation (25 drops)** | Writer cold start + full-frame float64 stats blocked queue → added `ready` handshake + 4× strided `float32` stats → `0 drops`, queue peak `1/64` | [engine/writer_ipc.py](robocollect/engine/writer_ipc.py) · [sinks/video_encoder.py](robocollect/sinks/video_encoder.py) |
| **Post-`SIGKILL` exit hang** | Orphan `multiprocessing.Queue` feeder thread hung `atexit` → added `cancel_join_thread()` + `_closed` guard | [engine/writer_ipc.py](robocollect/engine/writer_ipc.py) |
| **MuJoCo multi-cam 6–8× slow render** | Default MSAA + shadows rendered high-poly CAD arms at 1.8–12 FPS → set `offsamples=0`, `shadowsize=0`, disabled `mjRND_SHADOW`/`mjRND_REFLECTION` → 6–8× speedup (Panda 61 FPS, SO-100 98 FPS) | [adapters/mujoco_arms/scene_builder.py](robocollect/adapters/mujoco_arms/scene_builder.py) · [adapter.py](robocollect/adapters/mujoco_arms/adapter.py) |
| **Adapter FPS cap vs pacer mismatch** | Adapter capped 20 Hz while pacer looped at 30 Hz, immediately flagged as `timestamp_interval` by live `RoboData` QC → unified `adapter.info().fps` as single source of truth | [engine/session.py](robocollect/engine/session.py) |
| **MuJoCo cross-thread WGL crash** | FastAPI worker thread vs WS/lifespan thread triggered Windows Access Violation → pinned dedicated 1-thread GL executor + multi-cam `open()` warmup + headless CPU projection fallback | [adapters/mujoco_arms/adapter.py](robocollect/adapters/mujoco_arms/adapter.py) |
| **Windows MCP stdio + spawn deadlock** | Active synchronous `ReadFile(stdin)` pipe lock froze spawned CPython children at 9.5 MB for 42.6s → detached Win32 `STD_INPUT/OUTPUT_HANDLE` to `os.devnull` around `Process.start()` → `0.89s` | [engine/writer_ipc.py](robocollect/engine/writer_ipc.py) |
| **High-rate chart flicker** | Rebuilding `uPlot` on every 10 Hz tick → instantiate once on mount + incremental `plot.setData()` + `ResizeObserver` | [TelemetryChart.tsx](frontend/src/cockpit/TelemetryChart.tsx) |

</details>

---

## 6. Where it fits

- **Who it's for:** individuals and small teams recording hundreds of teleop episodes per shift who need the capture node itself to hold up—8-point preflight, bounded memory, crash-recoverable writers. No robot yet? Validate the full chain on three MuJoCo arms first.
- **Pairs with RoboData:** RoboCollect handles steady capture with native LeRobot v2.1 output; curation, repair, lag alignment, and LeRobot v3.0 export go to sister project [RoboData Workbench](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform), chained through dual MCP.
- **Scope:** focused on single-machine / edge capture reliability; fleet scheduling, accounts, and cloud upload orchestration are out of scope.
- **Timing:** synthetic rigs and USB webcams produce high-resolution monotonic capture timestamps; for hardware-triggered sync, plug the driver in through `robocollect.adapters`.

## License

[MIT](LICENSE)
