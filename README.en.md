# RoboCollect Station

**Process-isolated edge capture engine with 8-point preflight, bounded IPC, atomic crash recovery, and optional dual-MCP orchestration.**

[简体中文（默认）](README.md) | **English** | [Architecture Guide](docs/ARCHITECTURE.md) | [Quality Contract](CONSTRAINTS.md) | [Changelog](CHANGELOG.md)

[![CI](https://github.com/MAHONGHAO1/RoboCollect-Station/actions/workflows/tests.yml/badge.svg)](https://github.com/MAHONGHAO1/RoboCollect-Station/actions/workflows/tests.yml)
[![Python 3.10–3.12](https://img.shields.io/badge/python-3.10--3.12-blue.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![MCP Ready](https://img.shields.io/badge/MCP-8%20Tools%20%7C%20Ops%20Only-4338ca.svg)](#4-optional-low-frequency-orchestration-plane-dual-mcp)
[![Sister Project](https://img.shields.io/badge/Downstream-RoboData%20Workbench-059669.svg)](https://github.com/MAHONGHAO1/RoboData-Workbench)
[![Interactive Sandbox](https://img.shields.io/badge/Live%20Demo-GitHub%20Pages%203D-0ea5e9.svg)](https://mahonghao1.github.io/RoboCollect-Station/)

RoboCollect Station is a crash-proof edge capture control plane for **real-robot embodied data collection** (released `v0.4.1`, with the `v0.5` reliability core merged on `main`). Paired with **[RoboData Workbench](https://github.com/MAHONGHAO1/RoboData-Workbench)**, it forms one continuous pipeline: pre-shift checks & calibration → crash-safe edge recording & capture-time QC → cross-source curation, 3×3 VLM pre-annotation, and `LeRobot v3.0` export.

> **Scope & control boundary**: Development is focused strictly on **crash-proof real-robot capture and capture-time quality loops** — not competing with Isaac Lab or RoboTwin on simulation data generation. The built-in DeepMind `mujoco_menagerie` arms (Franka Emika Panda, SO-ARM100, ALOHA 2) and Three.js 3D twin are **frozen as a zero-hardware demo sandbox and CI regression harness**. Real-time capture runs inside the local deterministic state machine; LLMs never enter the servo loop, and the optional MCP server stays scoped to low-frequency ops.

![RoboCollect Station live demo](docs/assets/robocollect-cockpit-demo.gif)
*14-second capture: Franka Emika Panda dual-cam load and 8-point preflight → `LeRobot v2.1` recording with calibration and sync sidecars → live `RoboData` check green → hot-switch to 14-DOF ALOHA 2 bimanual → inject C3 `SIGKILL` into `QUARANTINED` → 1-click recovery keeping committed episodes intact.*

> **Latest on `main` (reliability core)**: added `robocollect verify` dataset invariant checker; tiered frame-drop fill/quarantine keeping timestamps and video aligned under slow-disk backpressure; six-phase `fsync` + WAL two-phase commit, idempotent roll-forward recovery, startup orphan sweep, and incremental `sha256sums.json` — building on `v0.4.1` soft-alignment time sync (`meta/sync_audit.jsonl`), `AX=XB` hand-eye calibration, and 8-point `HTTP 409` preflight gating.

```bash
# Zero-hardware cockpit demo
pip install "robocollect-station[web]"
robocollect serve

# Add 3-robot MuJoCo physics and official MCP Server
pip install "robocollect-station[web,sim,mcp]"
robocollect mcp
```

<details>
<summary>Optional extras and headless CLI commands</summary>

Core CLI depends only on `numpy`, `pyarrow`, `av`, `pillow`, and `psutil`:

```bash
pip install robocollect-station
pip install "robocollect-station[web]"
pip install "robocollect-station[web,camera]"
pip install "robocollect-station[web,sim]"
pip install "robocollect-station[mcp]"
```

```bash
robocollect doctor --json
robocollect verify-chaos --json
robocollect bench --duration 30 --fps 30 --width 640 --height 480
robocollect record --adapter mujoco_arm --env-id franka_panda --duration 3 --output-dir ./demo_panda
```

</details>

---

## 1. Comparison

| Dimension | Ad-Hoc Scripts | ROS 2 `rosbag2` | Onboarding Wizards | **RoboCollect Station · MIT** |
| :--- | :--- | :--- | :--- | :--- |
| **Preflight gate** | Manual | None | Basic connect check | **8 checks bound to config fingerprint, `HTTP 409`** |
| **Writer isolation** | Single process | No edge FSM | No isolated writer | **Spawned writer subprocess + 64-frame queue** |
| **Crash safety** | Corrupts output dir | Unfinalized files | Metadata drift | **Staging + `wal.json` commit, quarantine recovery** |
| **Fault regression** | None | Manual setup | None | **Built-in `C1–C6` chaos sandbox & `bench` gate** |
| **Extensibility** | Coupled per rig | Tied to ROS | Coupled hardware | **4 `entry_points` plugin layers + `<=300` LOC guard** |
| **Agent control** | None | None | None | **`robocollect mcp` 8 tools + `robodata mcp` 12 tools** |

---

## 2. Four-Layer Architecture

![RoboCollect Station × RoboData Workbench Architecture](docs/assets/robocollect-architecture.png)

1. **Preflight gate `preflight/`**: checks adapter probe, monotonic clock, symlink-free writable directory, disk headroom, PyAV H.264 encode loop, capture budget, time sync, and calibration readiness.
2. **Process-isolated writer `engine/` + `sinks/`**: main process runs sampling, FSM, and preview; the spawned writer encodes H.264, Parquet, and checksums inside `.robocollect_staging/<run_id>/` before file-locked atomic commit.
3. **Chaos sandbox `faults/`**: `C1` camera dropout, `C2` slow-disk backpressure, `C3` writer `SIGKILL` quarantine, `C4` low-disk block, `C5` timestamp jump + joint spike injection for RoboData QC checks, and `C6` atomic discard-last rollback.
4. **Extensions `examples/`**: register adapters and sinks via `importlib.metadata.entry_points`; see [custom_adapter_plugin.py](examples/custom_adapter_plugin.py), [custom_jsonl_sink.py](examples/custom_jsonl_sink.py), and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
5. **Quality contract [CONSTRAINTS.md](CONSTRAINTS.md)**: [test_architecture_constraints.py](tests/test_architecture_constraints.py) enforces `<=300` LOC, `C901 <= 10`, strict `mypy` across 56 files, zero dead code, and AST layer rules.

---

## 3. 30-Second Sustained Benchmark & Verification

![RoboCollect Station 30-Second Sustained Benchmark](docs/assets/robocollect-bench-30s.png)

Windows 11, Python 3.12.16, dual `640×480 @ 30 Hz` RGB + 12-DOF:

| Metric | 10 s Baseline | **30 s Sustained** | Gate |
| :--- | ---: | ---: | :--- |
| Frames written / dropped | 275 / 25 | **901 / 0** | 0 drops |
| Steady-state FPS | 27.49 Hz | **30.02 Hz** | 30.0 Hz |
| Queue peak | 64 | **1** | < 64 |
| Step latency P50 / P95 / P99 | 0.89 / 1.52 / 3.02 ms | **1.33 / 4.31 / 5.70 ms** | P99 < 33.3 ms |
| Parent RSS peak | 181.28 MB | **67.19 MB** | Bounded |
| Writer RSS peak | 83.09 MB | **86.68 MB** | +0.18 MB growth |

- **Three MuJoCo arms:** Franka Panda `0.9 mm` IK grasp precision, SO-ARM100 `0.5 mm`, and 14-DOF 3-cam ALOHA 2, with offline procedural MJCF fallback.
- **Verification suite:** Ruff / mypy / vulture zero issues, Pytest `29/29`, `verify-chaos` `6/6`, Vitest `6/6`, Playwright E2E `3/3`.

---

## 4. Optional Low-Frequency Orchestration Plane (Dual MCP)

Hands-on capture at the rig uses low-latency gamepads/station controls and the deterministic FSM — **MCP does not replace operator teleoperation**. Instead, mount `robocollect mcp` alongside `robodata mcp` as an optional low-frequency ops layer for pre-shift checks, unattended chaos regression, simulation batches, and post-shift QC/export handoff:

```json
{
  "mcpServers": {
    "robocollect": { "command": "robocollect", "args": ["mcp"] },
    "robodata": { "command": "robodata", "args": ["mcp"] }
  }
}
```

Pass `["mcp", "--attach", "http://127.0.0.1:8764"]` after starting `robocollect serve` to mirror agent calls live in the browser cockpit.

Verified over real `stdio`: `robocollect mcp` recorded 36 dual-cam `franka_panda` frames → `robodata mcp` scored `100.0` with zero issues and exported `LeRobot v3.0`; enabling C5 injected faults triggered `signal_step_spike` and `timestamp_interval`.

---

## 5. Screenshots & Systems Fixes

**Franka Emika Panda — Three.js 3D twin & dual MuJoCo cams**
![RoboCollect Station Franka Panda](docs/assets/cockpit-panda-live.png)

**ALOHA 2 bimanual — 3 synced cameras & 14-DOF telemetry**
![RoboCollect Station ALOHA 2](docs/assets/cockpit-aloha-bimanual.png)

**SO-ARM100 English workstation & crash recovery audit**
![RoboCollect Station SO-ARM100](docs/assets/cockpit-dark-en.png)

**GitHub Pages zero-install 3D sandbox**
![RoboCollect Station 3D Sandbox](docs/assets/pages-static-demo.png)

<details>
<summary>8 systems fixes with source links</summary>

| Issue | Fix | Source |
| :--- | :--- | :--- |
| Windows 15.6 ms clock ticks | Switched to `time.perf_counter_ns()` | [preflight/checks.py](robocollect/preflight/checks.py) |
| Cold-start queue saturation | Added writer `ready` handshake and 4× strided stats | [engine/writer_ipc.py](robocollect/engine/writer_ipc.py) · [sinks/video_encoder.py](robocollect/sinks/video_encoder.py) |
| Post-`SIGKILL` exit hang | Added `cancel_join_thread()` and `_closed` guard | [engine/writer_ipc.py](robocollect/engine/writer_ipc.py) |
| Slow multi-cam MuJoCo render | Disabled `offsamples`/`shadowsize` for 6–8× speedup | [adapters/mujoco_arms/scene_builder.py](robocollect/adapters/mujoco_arms/scene_builder.py) |
| Adapter FPS vs. pacer drift | Unified `adapter.info().fps` as single clock source | [engine/session.py](robocollect/engine/session.py) |
| Cross-thread WGL crash | Pinned dedicated 1-thread GL executor | [adapters/mujoco_arms/adapter.py](robocollect/adapters/mujoco_arms/adapter.py) |
| Windows MCP stdio deadlock | Redirected stdio to `os.devnull` around `Process.start()` | [engine/writer_ipc.py](robocollect/engine/writer_ipc.py) |
| `uPlot` 10 Hz flicker | Single mount + incremental `plot.setData()` | [TelemetryChart.tsx](frontend/src/cockpit/TelemetryChart.tsx) |

</details>

---

## 6. Where it fits & Roadmap

Built for individuals and small teams capturing hundreds of real-robot teleop episodes per shift who care about crash safety and data quality at capture time. Post-collection curation, lag alignment, cohort selection, 3×3 VLM pre-annotation, and multi-day merges are handled by **[RoboData Workbench](https://github.com/MAHONGHAO1/RoboData-Workbench)**.

- **`v0.5` Real-robot reliability baseline (core merged on `main`)**: dataset invariant checker (`robocollect verify`), tiered frame-drop isolation, and six-phase crash-safe atomic commit are in place; next up are the thin LeRobot hardware adapter (reusing SO-100/101 community drivers), foot-pedal/hotkey loop capture, and validated `export --v3`.
- **`v0.6` Quality-at-Capture loop**: bring `RoboData`'s pure-CPU millisecond QC checks onto the station for 1-second post-episode traffic-light feedback, live 8×8 workspace coverage guidance with action-conflict alerts, and a non-intrusive directory **Companion Watch Mode** that works alongside existing ROS 2 / LeRobot / UMI recording scripts.
- **Frozen scope**: built-in MuJoCo simulation and 3D viewport stay strictly as zero-hardware demo/CI test harnesses; MCP remains low-frequency ops only.

## License

[MIT](LICENSE)
