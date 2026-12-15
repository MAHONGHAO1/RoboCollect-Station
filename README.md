# RoboCollect Station

[中文文档](README.zh-CN.md) | Upstream sister tool to [RoboData Workbench](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform)

**Process-isolated, bounded-memory embodied AI edge data collector with one-click chaos fault injection and native LeRobot v2.1 output.**

Unlike plug-and-play teleop wizards (`lerobot`/`leLab`, `phosphobot`), RoboCollect Station focuses exclusively on the **edge reliability layer** that determines whether long-horizon real-robot demonstrations survive slow disks, camera dropouts, and abrupt process crashes without corrupting committed datasets.

---

## 3-Minute Zero-Hardware Demo

```bash
pip install "robocollect-station[web]"
robocollect serve
```

Opens `http://127.0.0.1:8764` with zero robot hardware required:

1. **Run 6-Point Preflight (`IDLE -> ARMED`)**: checks adapter probe, monotonic clock, symlink-free writable directory, disk headroom, PyAV H.264 round-trip encoder, and frame-rate budget. Backend enforces this gate (`HTTP 409` if bypassed).
2. **Record Clean Episode (`LeRobot v2.1`)**: spawns an isolated `spawn` writer subprocess streaming H.264 `yuv420p` MP4 + Parquet + `meta/episodes_stats.jsonl` + `sha256sums.json` via atomic staging.
3. **Toggle Edge Chaos (`C1`–`C6`)**: inject camera dropout (`DEGRADED`), 80 ms/frame slow-disk backpressure (watch bounded IPC queue fill while writer RSS stays flat), or hard `SIGKILL` on the writer subprocess (`QUARANTINED -> RECOVERING`, leaving committed episodes untouched).
4. **Verify in RoboData Workbench**: click **Run RoboData Check** (or run `robodata check --data-root <dir>`). Normal episodes pass with `0 issues`; C5 fault-injected episodes trigger `timestamp_interval` and `signal_step_spike` live.

---

## Verified Local Benchmark & Chaos Evidence

Measured on Windows 11 (Python 3.12.16, dual `640×480` RGB streams @ 30 Hz, 10 s sustained):

| Metric | Before Cold-Start & Stats Optimization | Current (`v0.1.0`) | Gate |
| --- | --- | --- | --- |
| Frames written / dropped | 275 / 25 | **300 / 0** | 0 drops |
| Achieved capture rate | 27.49 Hz | **30.00 Hz** | 30 Hz |
| Max bounded queue depth (cap 64) | 64 | **1** | < 64 |
| Step latency (P50 / P95 / P99) | 0.89 / 1.52 / 3.02 ms | **1.03 / 1.95 / 2.62 ms** | < 33.3 ms |
| Parent RSS peak | 181.28 MB | **65.61 MB** | Bounded |
| Writer subprocess RSS peak (growth) | 83.09 MB (+0.18 MB) | **84.48 MB (+0.13 MB)** | < 350 MB |

Deterministic chaos gate (`robocollect verify-chaos --json`): **6 / 6 passed** (`C1` camera dropout recovery, `C2` slow-disk backpressure, `C3` writer `SIGKILL` atomic recovery, `C4` preflight hard block, `C5` intentional bad-episode QC detection, `C6` atomic discard-last rollback).

---

## Optional Hardware & Physics Extras

Core CLI requires only `numpy`, `pyarrow`, `av`, `pillow`, and `psutil`:

```bash
pip install robocollect-station                 # Core CLI, synthetic rig, verify-chaos, bench
pip install "robocollect-station[web]"          # FastAPI + React/uPlot Edge Cockpit UI
pip install "robocollect-station[web,camera]"   # + Local USB/laptop webcam adapter
pip install "robocollect-station[web,sim]"      # + Gymnasium MuJoCo Reacher-v5 / Pusher-v5 adapter
```

---

## Explicit Non-Goals (Scope Boundaries)

- Not a fleet management SaaS: no user login, operator whitelists, shift scheduling, or cloud upload orchestrators.
- Does not modify existing datasets in place: post-collection inspection, reversible trimming/repair, and LeRobot v3.0 refinement belong to [RoboData Workbench](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform).
- Does not claim physical robot hardware synchronization on synthetic/webcam rigs; timestamps reflect monotonic capture pacing.

## License

MIT
