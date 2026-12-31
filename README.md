# RoboCollect Station

**边缘多臂数采引擎：录前 8 项体检、写盘隔离防 OOM、崩溃原子隔离与可选双 MCP 编排。**

**简体中文（默认）** | [English](README.en.md) | [架构设计](docs/ARCHITECTURE.md) | [质量红线](CONSTRAINTS.md) | [更新日志](CHANGELOG.md)

[![CI](https://github.com/MAHONGHAO1/RoboCollect-Station/actions/workflows/tests.yml/badge.svg)](https://github.com/MAHONGHAO1/RoboCollect-Station/actions/workflows/tests.yml)
[![Python 3.10–3.12](https://img.shields.io/badge/python-3.10--3.12-blue.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![MCP Ready](https://img.shields.io/badge/MCP-8%20Tools%20%7C%20Ops%20Only-4338ca.svg)](#四可选低频编排控制面双-mcp-串联巡检回归与质检)
[![Sister Project](https://img.shields.io/badge/Downstream-RoboData%20Workbench-059669.svg)](https://github.com/MAHONGHAO1/RoboData-Workbench)
[![在线交互沙盒](https://img.shields.io/badge/Live%20Demo-GitHub%20Pages%203D-0ea5e9.svg)](https://mahonghao1.github.io/RoboCollect-Station/)

RoboCollect Station 是面向具身智能**真机边缘数采**的防崩溃工位控制面（已发布 `v0.4.1`，`main` 已合入 `v0.5` 可靠性底座），与下游 **[RoboData Workbench](https://github.com/MAHONGHAO1/RoboData-Workbench)** 共享暗黑工作站视觉体系，组成「录前体检与手眼标定 → 边缘防崩溃落盘与现场质检 → 跨源清洗修复、3×3 预标注与 LeRobot v3.0 导出」完整链路。

> **定位与边界（战略收敛）**：本项目全力聚焦**真机防崩溃采集与采集现场实时质检**，不与 Isaac Lab / RoboTwin 等平台竞争仿真数据生成。内置的三款 DeepMind `mujoco_menagerie` 机械臂（Franka Emika Panda、SO-ARM100、ALOHA 2 双臂）与 Three.js 3D 视口**仅作为零硬件体验沙盒与 CI 自动化回归测试桩**（功能冻结）。高频遥操与实时采集全程运行在本地确定性状态机中，绝不把大模型放进实时伺服控制环；内置 MCP Server 仅服务于低频运维编排（盘前巡检、混沌回归与盘后交接）。

![RoboCollect Station 实机全链路演示](docs/assets/robocollect-cockpit-demo.gif)
*14 秒录屏：Franka Emika Panda 双摄加载与 8 项班前体检 → 落盘 LeRobot v2.1 及标定同步副文件 → 调用 `RoboData` 质检通过 → 切换 14-DOF ALOHA 2 双臂三摄 → 注入 C3 写盘强杀进入 `QUARANTINED` → 一键隔离恢复，已提交剧集保持完好。*

> **最新 `main` 可靠性底座升级**：新增 `robocollect verify` 数据集不变量校验器；分级丢帧补位与超限自动隔离，消除慢盘背压下时间戳与视频帧错位；六阶段 `fsync` + WAL 两阶段防崩溃提交、幂等前滚恢复、启动孤儿清扫与增量 `sha256sums.json`；叠加 `v0.4.1` 多流软同步 `meta/sync_audit.jsonl`、Eye-to-Hand/Eye-in-Hand `AX=XB` 标定与 8 项体检 `HTTP 409` 硬门禁。

```bash
# 零硬件体验驾驶舱
pip install "robocollect-station[web]"
robocollect serve

# 附加三臂 MuJoCo 物理仿真与官方 MCP Server
pip install "robocollect-station[web,sim,mcp]"
robocollect mcp
```

<details>
<summary>展开：分层依赖安装与纯命令行验证</summary>

核心 CLI 仅依赖 `numpy`、`pyarrow`、`av`、`pillow` 与 `psutil`：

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

`launchers/` 内置 Windows `.bat` 与 macOS `.command` 双击启动脚本。

</details>

---

## 一、与常规采集脚本的对比

工位连续录几百条轨迹时，常见问题集中在录前漏检、慢盘 OOM、写盘强退污染已有数据，以及改代码后缺乏故障回归手段：

| 维度 | 自写采集脚本 | ROS 2 `rosbag2` | 入门遥操向导 | **RoboCollect Station · MIT** |
| :--- | :--- | :--- | :--- | :--- |
| **班前门禁** | 人工目视 | 无硬件门禁 | 基础连接检查 | **8 项体检绑定配置指纹，未过拦截 `HTTP 409`** |
| **写盘隔离** | 单进程同步写 | 无帧级背压控制面 | 无隔离写盘控制面 | **独立 `spawn` 写盘进程 + 64 帧有界队列** |
| **崩溃保护** | 残文件污染目录 | 易留损坏包 | 元数据易失配 | **Staging + `wal.json` 原子提交，崩溃进隔离区** |
| **故障回归** | 无 | 手工模拟 | 无内置回归 | **内置 `C1–C6` 混沌沙盒与稳态压测** |
| **扩展架构** | 耦合硬件 | 强绑 ROS | 耦合特定设备 | **四层 `entry_points` 插件 + AST 守卫 + 文件 `<=300` 行** |
| **Agent 协同** | 无 | 无 | 无 | **`robocollect mcp` 8 工具直连 `robodata mcp` 12 工具** |

---

## 二、四层架构与工程机制

![RoboCollect Station × RoboData Workbench 系统架构与双 MCP 协同全景图](docs/assets/robocollect-architecture.png)

1. **8 项班前体检门禁 `preflight/`**：校验适配器探活、高精度单调时钟、无软链可写目录、磁盘余量、PyAV H.264 编解码回环、帧率预算、时间同步与手眼标定状态；配置指纹按硬件与输出参数计算，切换任务描述无需重检。
2. **独立写盘子进程与原子提交 `engine/` + `sinks/`**：主进程负责采样、状态机与预览；视频编码、Parquet 与校验清单在独立子进程流式写入 `.robocollect_staging/<run_id>/`，停录后加锁原子提升，崩溃自动转入 `QUARANTINED`。
3. **混沌故障注入 `faults/`**：支持 `C1` 相机断连自愈、`C2` 慢盘背压、`C3` 写盘 `SIGKILL` 隔离、`C4` 低磁盘拦截、`C5` 注入时钟跳变与毛刺供下游质检联调、`C6` 末集原子撤销。
4. **插件扩展 `examples/`**：通过 `importlib.metadata.entry_points` 挂载自定义硬件与存储，附可运行示例 [custom_adapter_plugin.py](examples/custom_adapter_plugin.py) 与 [custom_jsonl_sink.py](examples/custom_jsonl_sink.py)，详见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。
5. **自动化质量契约 [CONSTRAINTS.md](CONSTRAINTS.md)**：[test_architecture_constraints.py](tests/test_architecture_constraints.py) 在 CI 中校验单文件 `<=300` 行、`C901 <= 10`、`mypy` 56 文件零错、`vulture` 零死代码及依赖方向。

---

## 三、30 秒持续压测与联调实测

![RoboCollect Station 30 秒持续压测与优化前后实测对比图](docs/assets/robocollect-bench-30s.png)

测试环境：Windows 11，Python 3.12.16，双路 `640×480 @ 30 Hz`，12-DOF：

| 指标 | 优化前 10 s 基线 | **30 s 持续实测** | 门禁 |
| :--- | ---: | ---: | :--- |
| 写入帧 / 丢帧 | 275 / 25 | **901 / 0** | 0 丢帧 |
| 稳态帧率 | 27.49 Hz | **30.02 Hz** | 30.0 Hz |
| IPC 队列峰值 | 64 | **1** | < 64 |
| 单步延迟 P50 / P95 / P99 | 0.89 / 1.52 / 3.02 ms | **1.33 / 4.31 / 5.70 ms** | P99 < 33.3 ms |
| 主进程 RSS 峰值 | 181.28 MB | **67.19 MB** | 有界 |
| 写盘子进程 RSS 峰值 | 83.09 MB | **86.68 MB** | 净增 +0.18 MB |

- **三款 MuJoCo 机械臂**：Franka Panda 抓取精度 `0.9 mm`、SO-ARM100 精度 `0.5 mm`、ALOHA 2 双臂 14-DOF 三摄协同，附离线程序化 MJCF 回退方案。
- **质量门禁实测**：Ruff / mypy / vulture 全零，Pytest `29/29`，`verify-chaos` `6/6`，Vitest `6/6`，Playwright Chrome E2E `3/3`。

---

## 四、可选低频编排控制面（双 MCP 串联巡检、回归与质检）

工位现场录包走低延迟物理手柄/操作台与确定性状态机；**MCP 并非用于替代操作员手动遥操**，而是作为可选的低频自动化编排接口，同时挂载 `robocollect mcp` 与 `robodata mcp` 来串联盘前巡检、无人值守混沌回归、仿真批量采样以及盘后质检导出：

```json
{
  "mcpServers": {
    "robocollect": { "command": "robocollect", "args": ["mcp"] },
    "robodata": { "command": "robodata", "args": ["mcp"] }
  }
}
```

先启动 `robocollect serve` 再传入 `["mcp", "--attach", "http://127.0.0.1:8764"]`，Agent 操作会实时同步到浏览器驾驶舱。

<details>
<summary>展开：8 个 MCP 工具与双 MCP stdio 联调记录</summary>

| 工具名 | 权限 | 职责 |
| :--- | :--- | :--- |
| `get_session_status` | `readOnly` | 查看状态机、适配器、体检与隔离记录 |
| `list_capabilities` | `readOnly` | 列出已装扩展、适配器与下游 CLI |
| `configure_session` | `mutate` | 切换适配器、仿真环境、帧率与任务文案 |
| `run_preflight` | `idempotent` | 运行 8 项班前体检 |
| `record_episode` | `mutate` | 定长或手动启停录制并原子提交 |
| `chaos_control` | `destructive` | 控制 C1–C5 开关或触发 C3 强杀，需 `confirm=True` |
| `recover_or_discard` | `destructive` | 隔离恢复或撤销末集，需 `confirm=True` |
| `run_verification` | `readOnly` | 运行混沌回归或稳态压测 |

真实 `stdio` 联调：`robocollect mcp` 录制 36 帧 Franka Panda 双摄数据 → `robodata mcp` 质检得分 `100.0` 并导出 LeRobot v3.0；开启 C5 注入故障后准确检出 `signal_step_spike` 与 `timestamp_interval`。

</details>

---

## 五、界面实拍与工程修复索引

**Franka Emika Panda — Three.js 3D 数字孪生与真实双摄**
![RoboCollect Station Franka Panda](docs/assets/cockpit-panda-live.png)

**ALOHA 2 双臂 — 三路同步相机与 14 轴遥测**
![RoboCollect Station ALOHA 2](docs/assets/cockpit-aloha-bimanual.png)

**SO-ARM100 英文工作站与崩溃恢复审计**
![RoboCollect Station SO-ARM100](docs/assets/cockpit-dark-en.png)

**GitHub Pages 零安装 3D 沙盒**
![RoboCollect Station 3D Sandbox](docs/assets/pages-static-demo.png)

<details>
<summary>展开：8 个底层系统修复与源码索引</summary>

| 问题 | 解法 | 源码 |
| :--- | :--- | :--- |
| Windows 15.6 ms 时钟粒度 | 全面改用 `time.perf_counter_ns()` | [preflight/checks.py](robocollect/preflight/checks.py) |
| 冷启队列饱和与内存飙升 | 增加子进程 `ready` 握手与 4× 步长统计 | [engine/writer_ipc.py](robocollect/engine/writer_ipc.py) · [sinks/video_encoder.py](robocollect/sinks/video_encoder.py) |
| 强杀子进程后解释器卡死 | 显式调用 `cancel_join_thread()` 与 `_closed` 守卫 | [engine/writer_ipc.py](robocollect/engine/writer_ipc.py) |
| MuJoCo 多摄渲染偏慢 | 关闭 `offsamples`/`shadowsize`，提速 6–8× | [adapters/mujoco_arms/scene_builder.py](robocollect/adapters/mujoco_arms/scene_builder.py) |
| 适配器限频与时钟失配 | 统一以 `adapter.info().fps` 作为单一时钟源 | [engine/session.py](robocollect/engine/session.py) |
| MuJoCo 跨线程 GL 崩溃 | 绑定专用单线程 GL 执行器 | [adapters/mujoco_arms/adapter.py](robocollect/adapters/mujoco_arms/adapter.py) |
| Windows MCP stdio 管道死锁 | 启动子进程前临时将 stdio 指向 `os.devnull` | [engine/writer_ipc.py](robocollect/engine/writer_ipc.py) |
| uPlot 遥测高频重建卡顿 | 单次挂载后走 `plot.setData()` 增量更新 | [TelemetryChart.tsx](frontend/src/cockpit/TelemetryChart.tsx) |

</details>

---

## 六、适用场景与收敛路线图

适合需要在单机工位上连续录几百条真机遥操轨迹、关注断电防崩溃与现场数据质量的个人和中小团队；跨源清洗、物理修复、队列精选、预标注与多天合包交给姐妹项目 **[RoboData Workbench](https://github.com/MAHONGHAO1/RoboData-Workbench)**。

- **`v0.5` 真机防崩溃基线（底座已合入 `main`）**：已完成不变量校验 `robocollect verify`、分级丢帧隔离与六阶段防崩溃原子提交；后续补齐 LeRobot 通用真机适配器（复用 SO-100/101 等社区驱动）、脚踏/热键连录与一键稳态导出 `LeRobot v3.0`。
- **`v0.6` 采集现场质量闭环（核心差异化）**：前移 `RoboData` 纯 CPU 毫秒级质检核到工位（每条录完 1 秒红绿灯拦截与语音提示）、8×8 工作空间覆盖率实时导航与动作冲突预警，以及无需替换原有硬件脚本的**零侵入目录监工伴侣模式**。
- **明确冻结项**：内置 MuJoCo 仿真与 3D 视口仅作零硬件沙盒与 CI 回归桩，不再扩张仿真采集功能；MCP 维持低频运维边界。

## 开源协议

[MIT](LICENSE)
