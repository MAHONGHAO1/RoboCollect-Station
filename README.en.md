# RoboCollect Station

**Crash-safe edge capture workstation and 1-second quality-at-capture companion for real-robot teleoperation (`LeRobot` / `HDF5`).**

[简体中文（默认）](README.md) | **English** | [Architecture Guide](docs/ARCHITECTURE.md) | [Quality Contract](CONSTRAINTS.md) | [Changelog](CHANGELOG.md)

[![CI](https://github.com/MAHONGHAO1/RoboCollect-Station/actions/workflows/tests.yml/badge.svg)](https://github.com/MAHONGHAO1/RoboCollect-Station/actions/workflows/tests.yml)
[![Python 3.10–3.12](https://img.shields.io/badge/python-3.10--3.12-blue.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Downstream](https://img.shields.io/badge/Downstream-RoboData%20Workbench-059669.svg)](https://github.com/MAHONGHAO1/RoboData-Workbench)

Most wasted teleoperation shifts are discovered too late: an occluded wrist camera, dropped frames, 50 demonstrations clustered in the same corner of the desk, or a mid-shift crash that leaves an unfinalized Parquet chunk unreadable.

RoboCollect Station solves this in two complementary modes:

1. **Read-Only Companion Watch (`robocollect watch`)**: keep your existing recorder untouched. Point Watch at any `LeRobot v2.1 / v3.0` or per-episode `HDF5` folder for **100% read-only** 1-second red/yellow/green episode QC, human-readable failure reasons, and an 8×8 physical desk coverage heatmap showing where to place the next object.
2. **Crash-Safe Capture Station (`robocollect serve` / `shift` / `export --v3`)**: 8-point preflight gate, process-isolated writer with bounded queue, six-phase `fsync` + WAL atomic commits, staging red-light review gate (`REVIEW_PENDING`), and verified `LeRobotDataset v3.0` export.

![RoboCollect Watch on 50 real physical SO-100 episodes](docs/assets/watch-real-so100-dark.png)
*Live Watch capture on real physical SO-100 dataset `so100_sweet_pick` (50 real episodes, 39 real videos; preview shows ep #49 top-down view): 49 green / 1 yellow / 0 red (0% red false positives), 66% desk coverage via built-in forward kinematics highlighting the back-left cold zone (red ★), 16 ms eval latency, and 0 bytes modified in the watched folder.*

---

## Quick Start

> PyPI currently hosts `v0.4.1`; once `v0.5.0` ships after the 2-hour physical soak test, the PyPI wheel will bundle prebuilt frontend assets. Until then, **headless CLI commands** install directly from `main` via `pip install git+...` (no Node.js required), while the **browser workstation UI** (`watch` / `serve`) requires a source clone plus a one-time frontend build (`robocollect/_frontend_dist/` is gitignored and built at release time).

### 1. Companion Watch (keep your existing recorder, 100% read-only)

**Headless terminal monitor (no Node.js required):**

```bash
pip install "robocollect-station @ git+https://github.com/MAHONGHAO1/RoboCollect-Station.git"
# Use robocollect-station[formats] if watching per-episode HDF5 directories
robocollect watch ./path/to/your_dataset --headless
```

**Live browser dashboard (traffic-light banner + 8×8 desk heatmap + frame previews):**

```bash
git clone https://github.com/MAHONGHAO1/RoboCollect-Station.git
cd RoboCollect-Station
pip install -e ".[web]"   # Use ".[web,formats]" for per-episode HDF5 directories
cd frontend && npm ci && npm run build && cd ..
python scripts/sync_frontend_dist.py
robocollect watch ./path/to/your_dataset
```

All QC ledgers and coverage state live outside your dataset under `~/.cache/robocollect/watch/<hash>/`. The watched directory is never modified, renamed, or deleted.

### 2. Crash-Safe Capture & Verified v3.0 Export

```bash
# In the cloned repo above, add USB camera & official LeRobot extras
pip install -e ".[web,camera,lerobot]"

# Start workstation UI (default port 8764; Web hotkeys Space / ← / Enter work cross-platform)
robocollect serve --output-dir ./shift_run

# Or run continuous CLI shift capture (no frontend build needed; CLI TTY hotkeys currently bind on Windows)
robocollect shift --output-dir ./shift_run --task "pick_cup"

# Verify invariants and export filtered LeRobotDataset v3.0
robocollect verify ./shift_run --json
robocollect export ./shift_run -o ./shift_v3 --v3 --exclude-red --json
```

<details>
<summary>Optional dependency extras (local editable install)</summary>

Core CLI depends only on `numpy`, `pyarrow`, `av`, `pillow`, and `psutil` (zero runtime dependency on `RoboData`). From a local checkout (for browser UI extras `[web]`, run `cd frontend && npm ci && npm run build && cd .. && python scripts/sync_frontend_dist.py` once):

```bash
pip install -e .                      # Core CLI: record / verify / export / bench / verify-chaos
pip install -e ".[web]"               # FastAPI + Station/Watch UI
pip install -e ".[web,camera]"        # OpenCV async USB camera capture
pip install -e ".[web,formats]"       # h5py support for per-episode HDF5 watching
pip install -e ".[web,lerobot]"       # lerobot + datasets + pandas (hardware adapter & v3 loader check)
pip install -e ".[web,sim]"           # Optional zero-hardware MuJoCo sandbox (robocollect serve --demo)
pip install -e ".[mcp]"               # Optional low-frequency ops MCP server (8 tools)
```

</details>

---

## Core Capabilities

### 1. 1-Second 5-Point Capture QC & Red-Light Gate

Every completed episode runs 5 deterministic pure-NumPy CPU checks with browser audio chimes and optional speech feedback:

- **Sync & Integrity**: drop ratio, consecutive drop gaps, short episodes, and multi-camera timestamp skew.
- **Sampled Vision Checks**: blackout, frozen camera (max pixel delta to avoid wide-angle false positives), heavy occlusion, severe blur, and over/under-exposure.
- **Sensor Signals**: NaN/Inf, unit-aware (auto deg/rad) joint spikes, and stuck-joint detection.
- **Motion Quality**: head/tail idle ratio, mid-episode hesitation pauses, and excessive jerk.
- **Batch Coverage & Conflicts**: marginal 8×8 desk coverage gain and phase-aware opposing-action conflict warnings.

In managed recording mode, red-light episodes pause in `REVIEW_PENDING` staging without touching the committed dataset — press `←` to discard & retry, or `Enter` with an optional audit note to force-approve.

### 2. Three-Tier Physical Desk Coverage Guide (8×8)

Instead of opaque PCA plots, coverage maps directly onto physical desk quadrants:

1. **Explicit EEF XY**: direct projection when end-effector coordinates exist.
2. **Built-in Lightweight Arm FK**: automatic forward kinematics for SO-100/101, Franka, and ALOHA joint streams (auto-detecting degrees vs. radians and prefixed joint names).
3. **Unknown Arms**: polar reach-sector fallback plus a 10-second live-pose **4-Corner Desk Calibration** panel in the UI.

![RoboCollect Station managed workstation UI](docs/assets/station-workstation-dark.png)
*Managed Station mode: 8-point preflight bar, large traffic-light QC banner, live multi-camera wall, `chroma.js` Lab perceptual 8×8 desk coverage heatmap, recording controls, and chaos fault toggles.*

### 3. Crash-Safe Writer & Verified `LeRobot v3.0` Export

- **Isolated Writer Process**: main process handles sampling, FSM, and preview; H.264 encoding, Parquet writes, and checksums run in a spawned subprocess behind a 64-frame bounded queue.
- **Tiered Drop Policy**: fills tiny drops (`<= 1%` ratio and `<= 2` consecutive frames) with explicit audit rows in `meta/sync_audit.jsonl`, and rejects/quarantines worse runs so timestamps never drift from video frames.
- **Six-Phase Atomic Commit**: writes into `.robocollect_staging/<run_id>/` + `fsync` + `wal.json`, promotes atomically under file lock, updates incremental `sha256sums.json`, and sweeps orphans on startup.
- **Validated `export --v3`**: runs `robocollect verify`, supports `--exclude-red` / `--exclude-filled`, writes standard v3.0 `info.json`, `q01..q99` quantiles in `stats.json`, and pandas-indexed `meta/tasks.parquet`, and automatically verifies loading via official `LeRobotDataset` when installed.

---

## Verified Measurements (All Locally Reproduced)

### 1. Real Public Dataset Calibration (`robocollect watch`, 57 real episodes)

| Dataset | Format & Hardware | Episodes | Green / Yellow / Red | Measured Outcome |
| :--- | :--- | ---: | :---: | :--- |
| `so100_sweet_pick` | LeRobot v2.1 · Physical SO-100 (degrees) | 50 | **49 / 1 / 0** | **0% red FP**, 0 vision FP across 39 real videos, **66%** desk coverage via built-in FK, **0 bytes modified** |
| `wuji_lerobot_v3` | LeRobot v3.0 sharded | 2 | **2 / 0 / 0** | 100% green; parses v3.0 timestamp windows and task names |
| `aloha` | Per-episode HDF5 · Human teleop | 5 | **5 / 0 / 0** | 100% green |

### 2. Official `lerobot==0.7.1` Interop Tests (Windows 11, Python 3.12, PyTorch CPU)

| Test | Result | Observed Behavior |
| :--- | :--- | :--- |
| `robocollect export --v3` → `LeRobotDataset` load | **PASS (0 warnings)** | `official_loader_checked=true`, `official_loader_passed=true`; restores exact string `sample["task"]`, `[3, 240, 320]` video tensors, and `q01..q99` quantiles |
| Official `DataLoader` + 1 PyTorch train step | **PASS** | Real forward/backward/optimizer step succeeded (`loss=0.267`; auto-falls back from `torchcodec` to `pyav` when system FFmpeg DLLs are absent on Windows) |
| Watching live `lerobot==0.7.1` (defaults) | **0 crashes, `awaiting_flush`** | `DatasetWriter` leaves `data/chunk-000/file-000.parquet` without a Parquet footer until `100 MB` rollover or `finalize()`; Watch scores every episode immediately after `finalize()` |
| Watching live `lerobot==0.7.1` (tiny rollover) | **Detects ep `k-1` live** | With small `data_files_size_in_mb` and `metadata_buffer_size=1`, episode `k` seals episode `k-1`'s Parquet file and Watch scores it before `finalize()` (1-episode lag) |

### 3. 30-Second Sustained Benchmark & Reliability Gates

Windows 11, Python 3.12, dual `640×480 @ 30 Hz` RGB + 12-DOF:

| Metric | Measured | Gate |
| :--- | ---: | :--- |
| Frames written / dropped | **901 / 0** | 0 drops |
| Steady FPS / queue peak | **30.02 Hz** / **1 / 64** | 30 Hz / `< 64` |
| Step latency P50 / P95 / P99 | **1.33 / 4.31 / 5.70 ms** | P99 `< 33.3 ms` |
| Writer RSS growth | **+0.18 MB** (86.68 MB peak) | Bounded |
| Chaos suite `verify-chaos` | **6 / 6 pass** (`C1–C6` dropout, backpressure, `SIGKILL`, low-disk, fault inject, rollback) | All pass |
| Cross-platform CI (Ubuntu / Windows / macOS-15) | **8 / 8 pass** (~88% Python cov, 86% frontend cov, zero-mock Playwright E2E with 0 console errors) | All pass |

---

## Known Limitations

1. **2-hour physical rig soak test pending before `v0.5.0`**: package version remains `0.4.1`. The `lerobot_robot` adapter and `robocollect shift` are verified under fake-bus CI and real-dataset replay, but have not yet completed a 2-hour continuous physical hardware soak test; `v0.5.0` on PyPI waits for that soak log.
2. **Real-time visibility when watching `lerobot-record` (v3.0)**: verified empirically on `lerobot==0.7.1`, upstream keeps a single open `ParquetWriter` without writing the Parquet footer until `data_files_size_in_mb` (default `100 MB`) rolls over or `finalize()` runs at shift end. During that window `robocollect watch` stays read-only and displays `awaiting_flush` without crashing, then scores all episodes on rollover/finalize. For true 1-second post-episode blocking mid-shift, use `robocollect serve` / `robocollect shift`, or watch per-episode `LeRobot v2.1` / `HDF5` output.
3. **Upstream `lerobot==0.7.1` packaging & batch-encoding quirks**: bare `pip install lerobot` omits `datasets` and `pandas` (already included in `robocollect-station[lerobot]`); setting `batch_encoding_size > 1` on `lerobot==0.7.1` triggers an upstream `TypeError` in `dataset_writer.py` before metadata flush — keep `batch_encoding_size=1`.
4. **Scope boundary**: offline multi-day merging, kinematic repair, 3×3 VLM pre-annotation, and cohort curation live in **[RoboData Workbench](https://github.com/MAHONGHAO1/RoboData-Workbench)**. The built-in 3-arm MuJoCo simulation and Three.js 3D viewport are frozen as `--demo` / CI regression harnesses; optional `robocollect mcp` (8 tools) stays scoped to low-frequency ops only.

## License

[MIT](LICENSE)
