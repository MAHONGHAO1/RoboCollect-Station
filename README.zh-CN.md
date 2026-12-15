# RoboCollect Station · 具身智能边缘稳态数采工作台（v0.3.0）

[English README](README.md) ｜ [架构说明书](docs/ARCHITECTURE.md) ｜ [质量红线契约](CONSTRAINTS.md) ｜ 与自研 [RoboData Workbench](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform) 组成上下游工具链

**面向具身智能边缘采集的四层可插拔、进程隔离、有界内存录制控制面：内置 6 项班前体检门禁、一键混沌故障注入台、Gymnasium MuJoCo 物理仿真（`Reacher-v5` / `Pusher-v5`）与标准 LeRobot v2.1 原子落盘。**

开源社区已有面向入门硬件标定与遥操的 Web 工具（如 `huggingface/leLab`、`phosphobot`）。本项目不重复造硬件向导，而是专注解决边缘长录中最容易踩坑的**工程稳态层**：慢盘 IO 背压防 OOM、写盘进程突发崩溃零污染、相机断连显式降级，以及录完直接送入 `RoboData Workbench` 做只读体检与可逆修片。

---

## 3 分钟零硬件上手

```bash
pip install "robocollect-station[web]"
robocollect serve
```

如需运行真实物理引擎仿真（`Reacher-v5` 10-DOF / `Pusher-v5` 23-DOF），额外安装 `[sim]`：

```bash
pip install "robocollect-station[web,sim]"
robocollect serve
```

浏览器自动打开 `http://127.0.0.1:8764`：

1. **运行 6 项班前体检（`IDLE -> ARMED`）**：检查适配器探活、高精度单调时钟、输出目录可写且无符号链接、磁盘余量、PyAV H.264 编解码回环与帧率预算；后端按配置指纹硬拦截未过体检的录制请求（`HTTP 409`）。
2. **独立子进程录制标准 LeRobot v2.1**：采集主循环通过有界 IPC 队列向 `spawn` 写盘子进程流式送帧，边录边编码 H.264 `yuv420p` 与 Parquet，经暂存目录计算 `meta/episodes_stats.jsonl` 和 `sha256sums.json` 后原子提交；支持 WASD / 方向键实时遥操。
3. **一键拨动混沌故障注入（`C1`–`C6`）**：可现场注入相机断连（状态转 `DEGRADED`）、80 ms/帧慢盘背压（实时 `uPlot` 增量曲线可见有界队列攀升但写盘进程内存保持平线），或直接强杀写盘子进程（状态转 `QUARANTINED`，一键隔离崩溃暂存且已提交剧集 100% 完好）。
4. **一键送入 RoboData 体检**：点击右侧「一键运行体检」直接调用 `robodata check`（自动从 `ROBOCOLLECT_ROBODATA_BIN` 或系统 `PATH` 解析）：正常剧集与 MuJoCo 真实物理仿真剧集均为 0 问题通过；勾选 `C5` 注入时钟跳变与单帧毛刺后，下游当场精准检出 `timestamp_interval` 与 `signal_step_spike`。

---

## 本机实测数据（v0.2.0，2026-12-15）

### 1. 30 秒持续稳态压测（`2× 640×480 @ 30 Hz`）

测试条件：Windows 11，Python 3.12.16，双路 `640×480` 相机 + 12-DOF 双臂 @ 30 Hz 连续录制 30 秒（命令：`robocollect bench --duration 30 --fps 30 --width 640 --height 480`）：

| 实测指标 | 优化前（10 s 基线） | `v0.2.0` 30 秒持续实测 | 门禁要求 |
| --- | --- | --- | --- |
| 写入帧数 / 丢帧数 | 275 / 25 | **901 / 0** | 0 丢帧 |
| 实测达成帧率 | 27.49 Hz | **30.02 Hz** | 30 Hz |
| 有界队列峰值水位（上限 64） | 64 | **1** | < 64 |
| 单步采集延迟（P50 / P95 / P99） | 0.89 / 1.52 / 3.02 ms | **1.33 / 4.31 / 5.70 ms** | < 33.3 ms |
| 主进程峰值内存（RSS） | 181.28 MB | **67.19 MB** | 有界 |
| 写盘子进程峰值内存（30 秒增长） | 83.09 MB（+0.18 MB） | **86.68 MB（+0.18 MB）** | < 350 MB |

### 2. 真实 MuJoCo 物理仿真 + RoboData 跨仓验收

- **Gymnasium MuJoCo `Reacher-v5`（10-DOF）& `Pusher-v5`（23-DOF）**：离屏 OpenGL 渲染固定在专用单线程执行器内，避免跨线程 WGL/GLFW 崩溃；录制的真实物理轨迹通过 `robodata check --fail-on-incomplete`（13/13 规则全绿，得分 `100.0`，`0 issues`）。
- **确定性混沌回归门禁（`robocollect verify-chaos --json`）**：**6 / 6 全部通过**（`8.32 s`）。
- **端到端质量门禁**：Ruff 严格规则（`C901 <= 10`）0 错、`mypy` 强类型 0 错、`vulture` 0 死代码、所有生产源码文件 `<= 300` 行、Python 单测覆盖率 `87.56%`（门禁 `>= 85%`）、前端覆盖率 `86.64%` 行 / `93.15%` 函数（门禁 `>= 80%`）、Playwright 真实浏览器（含 Live MuJoCo + 暗黑英文 + 静态 Pages）3/3 全通过。

---

## 四层可插拔架构与扩展

所有易变组件收口为 4 个插件协议层（详见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) 与可运行示例 [examples/](examples/)）：

1. **硬件/仿真适配器**：`robocollect.adapters`（`HardwareAdapter` + `entry_points("robocollect.adapters")`），示例：[examples/custom_adapter_plugin.py](examples/custom_adapter_plugin.py)
2. **数据集落盘格式**：`robocollect.sinks`（`DatasetSink` + `entry_points("robocollect.sinks")`），示例：[examples/custom_jsonl_sink.py](examples/custom_jsonl_sink.py)
3. **班前门禁规则**：`robocollect.preflight`（基础 6 项 + `adapter.extra_preflight_checks()`）
4. **混沌故障钩子**：`robocollect.faults`（`FaultHook` 管道）

---

## AI Agent 接入（MCP Server，`v0.3.0`）

安装可选 `[mcp]` 插件后，可直接接入 Claude Desktop、Cursor、Antigravity 等任意 MCP 客户端（默认 `stdio` 进程内直调；加 `--attach http://127.0.0.1:8764` 可实时驱动已打开的浏览器驾驶舱）：

```bash
pip install "robocollect-station[mcp]"
robocollect mcp
# 或实时联动正在运行的浏览器驾驶舱：
robocollect mcp --attach http://127.0.0.1:8764
```

MCP 客户端配置示例（与 `robodata mcp` 双挂串联采集 → 质检）：

```json
{
  "mcpServers": {
    "robocollect": { "command": "robocollect", "args": ["mcp"] },
    "robodata": { "command": "robodata", "args": ["mcp"] }
  }
}
```

暴露 8 个强类型领域工具（含 `ToolAnnotations` 读写标注；`kill_writer` / `discard_last` 强制 `confirm=true` 二次确认）与 2 个开箱 Prompt 模板：`get_session_status`、`list_capabilities`、`configure_session`、`run_preflight`、`record_episode`、`chaos_control`、`recover_or_discard`、`run_verification`。

---

## 分层可选依赖

核心 CLI 仅依赖 `numpy`、`pyarrow`、`av`、`pillow`、`psutil`，不强绑重型可视化或物理引擎：

```bash
pip install robocollect-station                 # 纯核心 CLI + 合成双臂 + verify-chaos + bench
pip install "robocollect-station[web]"          # FastAPI + React/uPlot 边缘驾驶舱
pip install "robocollect-station[web,camera]"   # + 本机 USB/笔记本摄像头适配器
pip install "robocollect-station[web,sim]"      # + Gymnasium MuJoCo (Reacher-v5 / Pusher-v5) 物理仿真适配器
pip install "robocollect-station[mcp]"          # + 官方 MCP Server (stdio / --attach 实时联动驾驶舱)
```

---

## 明确边界（没做什么）

- 不做产线后台与多租户系统：不含账号权限、员工白名单、班次排班或云端上传调度队列。
- 不替代离线清洗：只负责上游稳态落盘，离线只读体检、可逆修片与 LeRobot v3.0 导出由姊妹项目 [RoboData Workbench](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform) 承接。
- 合成与摄像头适配器不宣称具备硬件触发微秒同步，时间戳仅代表单调采集节拍。

## 开源协议

MIT
