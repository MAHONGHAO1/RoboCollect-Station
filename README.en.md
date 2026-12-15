<!-- Copywriting note: Keep plain first-person voice, real first-hand numbers, and honest boundaries. -->
# RoboCollect Station

**Don't spend an afternoon teleoperating a robot only to discover a slow disk blew up memory, cameras silently dropped frames, or a late crash corrupted the whole LeRobot dataset.**

[简体中文（默认）](README.md) | **English** | [Architecture Guide](docs/ARCHITECTURE.md) | [Quality Contract](CONSTRAINTS.md)

[![CI](https://github.com/MAHONGHAO1/RoboCollect-Station/actions/workflows/tests.yml/badge.svg)](https://github.com/MAHONGHAO1/RoboCollect-Station/actions/workflows/tests.yml)
[![Python 3.10–3.12](https://img.shields.io/badge/python-3.10--3.12-blue.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![MCP Ready](https://img.shields.io/badge/MCP-8%20Tools%20%7C%20stdio%20%2B%20--attach-4338ca.svg)](#-4-ai-agent-native-control-plane-dual-mcp)
[![Sister Project](https://img.shields.io/badge/Downstream-RoboData%20Workbench%20v2.5-059669.svg)](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform)
[![Interactive Sandbox](https://img.shields.io/badge/Live%20Demo-GitHub%20Pages-c43c1c.svg)](https://mahonghao1.github.io/RoboCollect-Station/)

I built **RoboCollect Station (`v0.3.0`)** from scratch as an open-source, process-isolated edge data collection control plane that pairs directly upstream with my sister project **[RoboData Workbench](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform)** (`robodata-workbench==2.5.0` on PyPI): **reliable edge recording (`LeRobot v2.1`) → read-only quality inspection, reversible repair, and `LeRobot v3.0` export**.

The community already has friendly hardware calibration & teleop wizards (`huggingface/leLab`, `phosphobot`). Where real collection sessions actually break is the **edge reliability layer**: missing preflight checks, slow-disk OOMs when video encoding shares the capture process, silent camera dropouts, and half-written metadata corrupting previously committed episodes after a crash. RoboCollect Station tackles that layer directly—and you can test every single failure mode and recovery path on your laptop in 3 minutes with zero robot hardware via the synthetic bimanual rig or live **Gymnasium MuJoCo** physics.

![RoboCollect Station Live Demo: MuJoCo Reacher-v5 Preflight -> Teleop Record -> RoboData 0 Issues -> C3 SIGKILL Quarantine -> Recovery](docs/assets/robocollect-cockpit-demo.gif)
*14-second real browser capture: switch to Gymnasium MuJoCo (`Reacher-v5`) → pass 6-point preflight → keyboard teleop recording to `LeRobot v2.1` → 1-click live `RoboData` check (`0 issues`) → inject C3 `SIGKILL` on the writer subprocess (`QUARANTINED`) → 1-click quarantine recovery leaving Episode 0 100% intact.*

```bash
# 3-minute zero-hardware demo (lean install, no heavy sim/CV deps forced)
pip install "robocollect-station[web]"
robocollect serve                             # opens http://127.0.0.1:8764 Edge Cockpit

# Add live MuJoCo physics (Reacher-v5 / Pusher-v5) + official MCP Server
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
pip install "robocollect-station[web,sim]"      # + Gymnasium MuJoCo (Reacher-v5 / Pusher-v5)
pip install "robocollect-station[mcp]"          # + Official MCP Server (stdio + --attach live cockpit proxy)
```

```bash
robocollect doctor --json
robocollect verify-chaos --json                                          # 6/6 deterministic chaos suite in ~8s
robocollect bench --duration 30 --fps 30 --width 640 --height 480        # 30s sustained dual-cam benchmark
robocollect record --adapter gymnasium_sim --env-id Pusher-v5 --duration 3 --output-dir ./demo_pusher
```

</details>

---

## 1. Why Ad-Hoc Scripts and Teleop Wizards Break on Long Shifts

| Dimension | Ad-Hoc Python Scripts | ROS 2 `rosbag2` | `LeRobot CLI` / `leLab` / `phosphobot` | **RoboCollect Station (MIT)** |
| :--- | :--- | :--- | :--- | :--- |
| **Hardware Preflight Gate** | Manual eyeballing | None | Basic connection check | **6-point preflight bound to config fingerprint; backend enforces `HTTP 409`** |
| **Writer Isolation & OOM Guard** | Same process; OOMs on slow disk | Local buffer without explicit edge FSM | Focused on teleop onboarding | **Spawn-isolated writer subprocess + bounded 64-frame queue + explicit `DEGRADED`** |
| **Crash Recovery** | Corrupts committed dataset dir | Unfinalized `.mcap`/`.db3` risk | Metadata / video count drift | **Staging + `wal.json` atomic commit; crashes move to `.robocollect_quarantine/`** |
| **Fault Self-Verification** | None | Manual fault setup | No built-in chaos suite | **One-click `C1–C6` chaos sandbox + `verify-chaos` 6/6 + `bench` gate** |
| **Extensibility & Anti-Rot** | Spaghetti edits per robot | Tightly coupled to ROS | Tightly coupled to format/rig | **4 pluggable protocol layers (`entry_points`) + AST guards + all prod files `<=300` LOC** |
| **AI Agent Integration** | None | None | None | **Official `robocollect mcp` (8 tools + `--attach`) paired with `robodata mcp` (12 tools)** |

---

## 2. Four-Layer Pluggable Architecture

![RoboCollect Station × RoboData Workbench Architecture & Dual-MCP Pipeline](docs/assets/robocollect-architecture.png)

1. **Preflight Gate (`preflight/`)**: verifies adapter probe, sub-microsecond monotonic clock (`perf_counter_ns`), symlink-free writable directory, disk headroom, PyAV H.264 round-trip encoding, and capture latency budget. Changing `task_prompt` preserves arming; changing hardware, MuJoCo env, FPS, or sink invalidates preflight automatically.
2. **Process-Isolated Atomic Writer (`engine/` + `sinks/`)**: main process handles constant-rate capture, explicit 7-state FSM, and telemetry; streaming PyAV H.264 `yuv420p` encoding, PyArrow Parquet, `meta/episodes_stats.jsonl`, and `sha256sums.json` run in a `spawn` child process writing exclusively to `.robocollect_staging/<run_id>/` before file-locked atomic commit.
3. **One-Click Chaos Sandbox (`faults/`)**: shared between UI and CI—`C1` camera dropout recovery, `C2` 80 ms/frame slow-disk bounded backpressure, `C3` hard `SIGKILL` on writer subprocess → `QUARANTINED`, `C4` preflight disk/encoder block, `C5` intentional `+0.45s` timestamp jump + joint spike for live RoboData QC verification, `C6` atomic discard-last rollback.
4. **Zero-Core-Edit Extensions (`examples/`)**: adapters and sinks register via `importlib.metadata.entry_points`; tested end-to-end across Windows `spawn` IPC in [custom_adapter_plugin.py](examples/custom_adapter_plugin.py) and [custom_jsonl_sink.py](examples/custom_jsonl_sink.py).
5. **Automated Anti-Rot Guardrails ([CONSTRAINTS.md](CONSTRAINTS.md))**: [test_architecture_constraints.py](tests/test_architecture_constraints.py) enforces `<= 300` LOC on every Python/TS production file, strict Ruff (`C901 <= 10`), strict `mypy` (50 files), `vulture` 0 dead code, AST layer direction, zero personal paths, and zero unapproved lint/type suppressions.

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

- **Real Gymnasium MuJoCo (`Reacher-v5` 10-DOF & `Pusher-v5` 23-DOF)**: offscreen OpenGL calls are pinned to a dedicated single-thread executor to eliminate Windows/macOS cross-thread GLFW crashes; recorded episodes pass `robodata check --fail-on-incomplete` with **`13/13` checks green, `100.0` score, `0 issues`**.
- **Full Suite**: Pytest **27/27 (87.39% coverage)**, `verify-chaos` **6/6 (8.32 s)**, Frontend Vitest **4/4 (86.64% lines / 93.15% funcs)**, Playwright real Edge E2E **3/3 passed (0 console errors)** across Live Synthetic, Live MuJoCo + RoboData QC, and Static GitHub Pages mode.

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

All tools carry MCP `ToolAnnotations` (`readOnlyHint` / `destructiveHint`), and destructive mutations (`kill_writer`, `discard_last`) enforce explicit `confirm=True`. Verified live over real `mcp.client.stdio.stdio_client`: `robocollect mcp` recorded 36 real MuJoCo `Reacher-v5` frames → `robodata mcp` confirmed `mean_score=100.0, flagged=0`, extracted a 36-point 3D trajectory, ran offline VLM triage, exported `LeRobot v3.0`, and caught C5 `['signal_step_spike', 'timestamp_interval']` on a follow-up fault run.

---

## 5. Live Cockpit Captures & Engineering Trade-Offs

**1. Live Gymnasium MuJoCo (`Reacher-v5`) + Incremental `uPlot` Telemetry + Live `RoboData` 0-Issue Check**
![Live MuJoCo Recording and RoboData Handoff](docs/assets/cockpit-mujoco-live.png)

**2. Live C3 Writer `SIGKILL` → `QUARANTINED` State with Committed `episode_000000` 100% Intact**
![Live C3 Writer Crash Quarantine](docs/assets/cockpit-chaos-quarantine.png)

**3. Dark Mode + English Dual-Camera Cockpit (`640×480 @ 30 Hz`)**
![Dark Mode English Cockpit](docs/assets/cockpit-dark-en.png)

<details>
<summary>6 real systems bugs diagnosed and solved during testing (with source links)</summary>

| Real Issue Hit | Root Cause & Fix | Source |
| :--- | :--- | :--- |
| **Windows 15.6 ms clock ticks** | `time.monotonic_ns()` returned `0.0 ms` on 2 ms probes → switched to `time.perf_counter_ns()` | [preflight/checks.py](robocollect/preflight/checks.py) |
| **Cold-start queue saturation (25 drops)** | Writer cold start + full-frame float64 stats blocked queue → added `ready` handshake + 4× strided `float32` stats → `0 drops`, queue peak `1/64` | [engine/writer_ipc.py](robocollect/engine/writer_ipc.py) · [sinks/video_encoder.py](robocollect/sinks/video_encoder.py) |
| **Post-`SIGKILL` exit hang** | Orphan `multiprocessing.Queue` feeder thread hung `atexit` → added `cancel_join_thread()` + `_closed` guard | [engine/writer_ipc.py](robocollect/engine/writer_ipc.py) |
| **MuJoCo cross-thread WGL crash** | FastAPI worker thread vs WS/lifespan thread triggered Windows Access Violation; cold `render()` took 111–170 ms → pinned dedicated 1-thread GL executor + `open()` warmup | [adapters/gymnasium_sim.py](robocollect/adapters/gymnasium_sim.py) |
| **Windows MCP stdio + spawn deadlock** | Active synchronous `ReadFile(stdin)` pipe lock froze spawned CPython children at 9.5 MB for 42.6s → detached Win32 `STD_INPUT/OUTPUT_HANDLE` to `os.devnull` around `Process.start()` → `0.89s` | [engine/writer_ipc.py](robocollect/engine/writer_ipc.py) |
| **High-rate chart flicker** | Rebuilding `uPlot` on every 10 Hz tick → instantiate once on mount + incremental `plot.setData()` + `ResizeObserver` | [TelemetryChart.tsx](frontend/src/cockpit/TelemetryChart.tsx) |

</details>

---

## 6. Explicit Non-Goals (When Not to Use It)

- **Fleet SaaS / multi-tenant ops**: no login, operator whitelists, shift scheduling, or cloud upload orchestrators.
- **Offline curation & format conversion**: handled by sister project [RoboData Workbench](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform) without modifying raw datasets in place.
- **Hardware trigger sync on synthetic/webcam rigs**: timestamps represent monotonic capture pacing; connect hardware-triggered drivers through `robocollect.adapters`.

## License

[MIT](LICENSE)
