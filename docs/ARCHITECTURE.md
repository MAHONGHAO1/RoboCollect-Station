# RoboCollect Station 架构设计说明书（v0.4.1）

本文档说明 RoboCollect Station 的四层可插拔架构、模块依赖方向约束，以及如何在不修改核心引擎代码的前提下扩展新机器人适配器、新数据集存储格式、新硬件自检规则和混沌故障注入钩子。

---

## 1. 总体架构与四层扩展点

RoboCollect 的核心定位是**具身智能边缘采集控制面与可靠落盘引擎**。所有易变部分被收口为 4 个基于协议（Protocol / ABC）的插件层，中间由薄编排内核 `engine/` 统一调度：

```mermaid
flowchart TB
    subgraph Surfaces["交互入口层 (Thin Surfaces)"]
        CLI["robocollect/cli.py + robocollect/mcp_server/ (FastMCP stdio)"]
        WEB["robocollect/web/ (FastAPI + WS + MJPEG)"]
        UI["frontend/ (React 19 + Three.js 3D + Resizable Dock + uPlot)"]
    end

    subgraph Core["核心控制面引擎 (robocollect/engine/)"]
        SESS["session.py (薄编排控制器)"]
        CFG["config.py + paths.py + snapshot.py"]
        SM["state_machine.py (7 状态显式 FSM)"]
        PACE["pacer.py (恒定频率采集循环)"]
        IPC["writer_ipc.py (父进程有界队列句柄)"]
        WP["writer_process.py (spawn 独立落盘子进程)"]
        REC["recovery.py + file_lock.py (原子提交与隔离恢复)"]
    end

    subgraph Plugins["四层可插拔扩展面"]
        ADP["1. adapters/ (HardwareAdapter + entry_points)"]
        SINK["2. sinks/ (DatasetSink + entry_points)"]
        PF["3. preflight/ (PreflightCheck 规则管道)"]
        FLT["4. faults/ (FaultHook 混沌钩子管道)"]
    end

    CLI --> SESS
    WEB --> SESS
    UI -.HTTP/WS/MJPEG.-> WEB
    SESS --> CFG & SM & PACE & IPC & REC
    SESS --> ADP & SINK & PF & FLT
    PACE --> ADP & FLT & IPC
    IPC == "spawn IPC (有界队列)" ==> WP
    WP --> SINK
    WP --> REC
```

### 四个扩展层的职责边界

| 扩展层 | 目录 | 协议接口 | 发现机制 | 内置实现 |
|---|---|---|---|---|
| **硬件/仿真采集层** | `robocollect/adapters/` | `HardwareAdapter` | `ADAPTER_REGISTRY` + `entry_points("robocollect.adapters")` | `mujoco_arm` (`franka_panda` / `so_arm100` / `aloha_bimanual`), `synthetic`, `webcam`, `gymnasium_sim` |
| **数据集落盘层** | `robocollect/sinks/` | `DatasetSink` + `StagedEpisodeWriter` | `SINK_REGISTRY` + `entry_points("robocollect.sinks")` | `lerobot_v21` (Parquet + MP4 + `episodes_stats.jsonl`) |
| **硬件门禁检查层** | `robocollect/preflight/` | `PreflightCheck` | 静态规则列表 + `adapter.extra_preflight_checks()` | 8 项班前体检（适配器/相机/时钟/磁盘/编码器/目录锁 + 多流时间同步与手眼标定检查，支持 HTTP 409 硬门禁） |
| **混沌故障注入层** | `robocollect/faults/` | `FaultHook` + `FaultPipeline` | `FaultPipeline` 有序组合 | C1 掉帧、C2 慢盘背压、C3 写进程强杀、C4 门禁拦截、C5 时间戳/关节异常、C6 脏 staging 恢复 |

---

## 2. 模块依赖方向红线（自动守护）

为了防止迭代中退化成耦合大泥球，`tests/test_architecture_constraints.py` 会在每次测试和 CI 中通过 Python AST 自动拦截违规导入与文件膨胀：

1. **单向依赖原则**：
   - `adapters/`、`sinks/`、`preflight/`、`faults/` **严禁反向导入** `web/` 或 `cli.py`。
   - `engine/writer_ipc.py` 与 `engine/writer_process.py` **严禁直接导入具体存储格式实现**（如 `lerobot_v21_*`），只能依赖 `sinks.protocol` 与 `sinks.registry`。
   - `web/` 是薄 HTTP/WS 转发壳，不承载核心状态机与磁盘原子提交逻辑。
2. **文件体量与复杂度红线**（详见仓库根目录 [CONSTRAINTS.md](../CONSTRAINTS.md)）：
   - `robocollect/` 下任意生产 `.py` 文件 `<= 300` 行；
   - `frontend/src/` 下任意生产 `.ts/.tsx` 文件 `<= 300` 行；
   - Ruff 圈复杂度 `C901 <= 10`，`mypy` 强类型检查零错误，`vulture` 零死代码；
   - 严禁源码和测试中硬编码开发者个人绝对路径（如 `C:\Users\...`、`/Users/...`、`/home/...`），下游 `robodata` CLI 仅通过 `ROBOCOLLECT_ROBODATA_BIN` 或系统 `PATH` 解析。

---

## 3. 核心数据流与可靠性保障

1. **Preflight 强门禁（配置指纹绑定）**：
   - 仅当 `adapter_id + fps + output_dir + camera_keys + sink_id` 与最近一次通过的 Preflight 指纹一致时，状态机才允许从 `ARMED` 进入 `RECORDING`。
   - 修改任务文本提示（`task_prompt`）不会误废硬件自检；切换机器人、帧率、环境或存储格式则强制失效并要求重检。
2. **进程隔离与有界背压**：
   - 主进程只负责恒定频率采样、状态机管理、实时遥测和前端预览；视频编码（PyAV/H.264）与 Parquet/统计写入全部隔离在 `spawn` 子进程 `writer_process.py` 中。
   - 跨进程队列固定上界（默认 `64` 帧）；背压超阈值时进入 `DEGRADED` 并采用 drop-newest 策略保稳态内存；若子进程意外崩溃或被 `SIGKILL`，主进程立刻切入 `QUARANTINED`，绝不拖垮前端与父进程。
3. **Staging + 原子提交 + 启动恢复**：
   - 录制数据仅写入 `.robocollect_staging/<run_id>/`，并附带 `wal.json`；
   - 停止录制完成编码后，在进程级文件锁（`file_lock.py`）保护下，由具体 `DatasetSink.commit_staged()` 原子提升到正式数据集目录；
   - 若落盘中途崩溃，残留目录将在恢复或下次启动时移入 `.robocollect_quarantine/<run_id>/`，并记录 `quarantine_reason.json`，确保正式数据目录零污染。

---

## 4. 扩展开发实战

### 4.1 接入自定义机器人硬件适配器（不改核心代码）

参考可运行的完整示例：[examples/custom_adapter_plugin.py](../examples/custom_adapter_plugin.py)。

1. 继承 `HardwareAdapter`，实现 `info()`、`open()`、`close()`、`probe()`、`read_step()`（可选覆盖 `set_control_input()` 与 `extra_preflight_checks()`）；
2. 在独立 Python 包的 `pyproject.toml` 声明入口点，或在运行时注册到 `ADAPTER_REGISTRY`：

```toml
[project.entry-points."robocollect.adapters"]
my_arm = "my_robot_pkg.adapter:register_adapter"
```

### 4.2 接入自定义数据集存储格式（不改核心代码）

参考可运行的完整示例：[examples/custom_jsonl_sink.py](../examples/custom_jsonl_sink.py)。

1. 继承 `StagedEpisodeWriter`（实现流式 `write_step()`、`finalize_staging()`、`close()`）；
2. 继承 `DatasetSink`（实现 `next_allocation()`、`open_staging()`、`commit_staged()`、`discard_last()`、`list_episodes()`）；
3. 声明 `entry_points` 或注册到 `SINK_REGISTRY`：

```toml
[project.entry-points."robocollect.sinks"]
my_format = "my_sink_pkg.sink:register_sink"
```

> 两种扩展均已由 `tests/test_extension_plugins.py` 端到端实测验证：在零修改核心代码的前提下，直接跑通 `EdgeSessionController` 的自检、子进程跨进程录制、提交、列出 episode 与撤回全流程。
