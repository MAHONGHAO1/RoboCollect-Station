# RoboCollect Station (v0.3.0)

[中文文档](README.zh-CN.md) | [Architecture Guide](docs/ARCHITECTURE.md) | [Quality Contract](CONSTRAINTS.md) | Upstream sister tool to [RoboData Workbench](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform)

**Process-isolated, bounded-memory embodied AI edge data collector with four pluggable extension layers, one-click chaos fault injection, Gymnasium MuJoCo physics (`Reacher-v5` / `Pusher-v5`), and native LeRobot v2.1 output.**

Unlike plug-and-play teleop wizards (`lerobot`/`leLab`, `phosphobot`), RoboCollect Station focuses exclusively on the **edge reliability layer** that determines whether long-horizon robot demonstrations survive slow disks, camera dropouts, and abrupt process crashes without corrupting committed datasets.

---

## 3-Minute Zero-Hardware Demo

```bash
pip install "robocollect-station[web]"
robocollect serve
```

To enable live headless MuJoCo physics simulation (`Reacher-v5` 10-DOF / `Pusher-v5` 23-DOF):

```bash
pip install "robocollect-station[web,sim]"
robocollect serve
```

Opens `http://127.0.0.1:8764` with zero robot hardware required:

1. **Run 6-Point Preflight (`IDLE -> ARMED`)**: checks adapter probe, monotonic clock, symlink-free writable directory, disk headroom, PyAV H.264 round-trip encoder, and frame-rate budget. Backend enforces this gate via hardware/IO config fingerprint (`HTTP 409` if bypassed).
2. **Record Clean Episode (`LeRobot v2.1`)**: spawns an isolated `spawn` writer subprocess streaming H.264 `yuv420p` MP4 + Parquet + `meta/episodes_stats.jsonl` + `sha256sums.json` via atomic staging. Supports WASD / Arrow keyboard teleop.
3. **Toggle Edge Chaos (`C1`–`C6`)**: inject camera dropout (`DEGRADED`), 80 ms/frame slow-disk backpressure (watch bounded IPC queue fill in incremental `uPlot` charts while writer RSS stays flat), or hard `SIGKILL` on the writer subprocess (`QUARANTINED -> RECOVERING`, leaving committed episodes untouched).
4. **Verify in RoboData Workbench**: click **Run RoboData Check** (resolved from `ROBOCOLLECT_ROBODATA_BIN` or `PATH`). Clean synthetic and real MuJoCo episodes pass with `0 issues`; C5 fault-injected episodes trigger `timestamp_interval` and `signal_step_spike` live.

---

## Verified Local Benchmark & MuJoCo Evidence (`v0.2.0`)

### 1. 30-Second Sustained Steady-State Benchmark (`2× 640×480 @ 30 Hz`)

Measured on Windows 11 (Python 3.12.16, `robocollect bench --duration 30 --fps 30 --width 640 --height 480`):

| Metric | Before Optimization (10 s) | `v0.2.0` 30 s Sustained | Gate |
| --- | --- | --- | --- |
| Frames written / dropped | 275 / 25 | **901 / 0** | 0 drops |
| Achieved capture rate | 27.49 Hz | **30.02 Hz** | 30 Hz |
| Max bounded queue depth (cap 64) | 64 | **1** | < 64 |
| Step latency (P50 / P95 / P99) | 0.89 / 1.52 / 3.02 ms | **1.33 / 4.31 / 5.70 ms** | < 33.3 ms |
| Parent RSS peak | 181.28 MB | **67.19 MB** | Bounded |
| Writer subprocess RSS peak (30 s growth) | 83.09 MB (+0.18 MB) | **86.68 MB (+0.18 MB)** | < 350 MB |

### 2. Real MuJoCo Physics + RoboData Interop & Quality Gates

- **Gymnasium MuJoCo (`Reacher-v5` & `Pusher-v5`)**: offscreen OpenGL calls are pinned to a dedicated single-thread executor to avoid cross-thread GLFW/WGL access violations; recorded datasets pass `robodata check --fail-on-incomplete` with `13/13` checks green (`score: 100.0`, `0 issues`).
- **Deterministic chaos gate (`robocollect verify-chaos --json`)**: **6 / 6 passed** in `8.32 s`.
- **Anti-rot quality bar (`CONSTRAINTS.md`)**: Ruff (`C901 <= 10`) 0 errors, `mypy` strict 0 errors, `vulture` 0 dead code, all production files `<= 300` lines, Python coverage `87.56%` (`>= 85%`), Frontend coverage `86.64%` lines / `93.15%` funcs (`>= 80%`), Playwright live E2E (Synthetic + MuJoCo + Static Pages) `3/3` passed with 0 console errors.

---

## Four Pluggable Extension Layers

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and runnable tested examples in [examples/](examples/):

1. **Adapters** (`robocollect.adapters`, `entry_points("robocollect.adapters")`): [examples/custom_adapter_plugin.py](examples/custom_adapter_plugin.py)
2. **Dataset Sinks** (`robocollect.sinks`, `entry_points("robocollect.sinks")`): [examples/custom_jsonl_sink.py](examples/custom_jsonl_sink.py)
3. **Preflight Rules** (`robocollect.preflight`, plus `adapter.extra_preflight_checks()`)
4. **Fault Hooks** (`robocollect.faults`, composable `FaultPipeline`)

---

## AI Agent Integration (MCP Server, `v0.3.0`)

Install the optional `[mcp]` extra to connect Claude Desktop, Cursor, or Antigravity via stdio (or attach live to a running browser cockpit with `--attach http://127.0.0.1:8764`):

```bash
pip install "robocollect-station[mcp]"
robocollect mcp
# Or drive a live browser cockpit in real time:
robocollect mcp --attach http://127.0.0.1:8764
```

```json
{
  "mcpServers": {
    "robocollect": { "command": "robocollect", "args": ["mcp"] },
    "robodata": { "command": "robodata", "args": ["mcp"] }
  }
}
```

Exposes 8 typed domain tools with MCP `ToolAnnotations` (`kill_writer` and `discard_last` require explicit `confirm=True`) plus 2 built-in workflow prompts: `get_session_status`, `list_capabilities`, `configure_session`, `run_preflight`, `record_episode`, `chaos_control`, `recover_or_discard`, and `run_verification`.

---

## Optional Hardware & Physics Extras

Core CLI requires only `numpy`, `pyarrow`, `av`, `pillow`, and `psutil`:

```bash
pip install robocollect-station                 # Core CLI, synthetic rig, verify-chaos, bench
pip install "robocollect-station[web]"          # FastAPI + React/uPlot Edge Cockpit UI
pip install "robocollect-station[web,camera]"   # + Local USB/laptop webcam adapter
pip install "robocollect-station[web,sim]"      # + Gymnasium MuJoCo Reacher-v5 / Pusher-v5 adapter
pip install "robocollect-station[mcp]"          # + Official MCP Server (stdio & --attach live proxy)
```

---

## Explicit Non-Goals (Scope Boundaries)

- Not a fleet management SaaS: no user login, operator whitelists, shift scheduling, or cloud upload orchestrators.
- Does not modify existing datasets in place: post-collection inspection, reversible trimming/repair, and LeRobot v3.0 refinement belong to [RoboData Workbench](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform).
- Does not claim physical robot hardware synchronization on synthetic/webcam rigs; timestamps reflect monotonic capture pacing.

## License

MIT
