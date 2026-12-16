<!-- Copywriting note: Lead with strengths and measured numbers. State scope once, in the closing 'Where it fits' section. Do not use self-labels like honest/candid/坦诚/老实/不宣称. -->
# RoboCollect Station

**别等在工位录了一下午真机，才发现硬盘写崩、半数轨迹静默丢帧，或者最后一次强退把整套 LeRobot 元数据一起污染。**

**简体中文（默认）** | [English](README.en.md) | [架构设计](docs/ARCHITECTURE.md) | [质量红线](CONSTRAINTS.md)

[![CI](https://github.com/MAHONGHAO1/RoboCollect-Station/actions/workflows/tests.yml/badge.svg)](https://github.com/MAHONGHAO1/RoboCollect-Station/actions/workflows/tests.yml)
[![Python 3.10–3.12](https://img.shields.io/badge/python-3.10--3.12-blue.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![MCP Ready](https://img.shields.io/badge/MCP-8%20Tools%20%7C%20stdio%20%2B%20--attach-4338ca.svg)](#-四ai-agent-原生控制面双-mcp-串联采集与质检)
[![Sister Project](https://img.shields.io/badge/Downstream-RoboData%20Workbench%20v2.6-059669.svg)](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform)
[![在线交互沙盒](https://img.shields.io/badge/Live%20Demo-GitHub%20Pages%203D-0ea5e9.svg)](https://mahonghao1.github.io/RoboCollect-Station/)

这是我针对具身智能边缘数采工程痛点从零净室写的开源采集控制面（当前版本 **`v0.4.1`**），与我的下游开源项目 **[RoboData Workbench](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform)**（PyPI `robodata-workbench==2.6.1`）共享同一套暗黑工作站视觉体系（对齐 Rerun.io / Foxglove / Linear），组成「**多流时间同步与手眼标定 → 边缘稳态落盘（LeRobot v2.1 + 标定/同步副文件）→ 只读质检、3D 视锥体复核与 LeRobot v3.0 精炼导出**」完整工具链。

开源社区已经有很多入门硬件标定与遥操向导（如 `huggingface/leLab`、`phosphobot`），但真正在工位连续录几百条轨迹时，最常翻车的不是“怎么连上电机”，而是**边缘可靠性层**：录制前漏检磁盘或编码器、慢盘 IO 把内存撑爆 OOM、相机掉帧静默吞掉、写盘进程突然崩溃把整套 `meta/info.json` 写残。RoboCollect Station 专注把这层工程控制面打穿，而且**不需要任何真机，3 分钟就能在自己电脑上通过 DeepMind `mujoco_menagerie` 三款主流真实机械臂（Franka Emika Panda / SO-ARM100 / ALOHA 2 双臂）+ Three.js 3D 数字孪生与实时 IK 拖拽 / 游戏手柄遥操完整验证每一项故障与恢复**。

![RoboCollect Station v0.4.0 实机全链路演示：Franka Panda 3D 物理采集 → RoboData 全绿 → ALOHA 2 双臂三摄切换 → C3 强杀隔离恢复](docs/assets/robocollect-cockpit-demo.gif)
*14 秒实机录屏：加载真实 DeepMind `mujoco_menagerie` Franka Emika Panda（7-DOF + `cam_front` + 腕部 Eye-in-Hand 相机）与 Three.js 3D 数字孪生 → 8 项班前体检（含时间同步 + 手眼标定就绪检查）全绿 → 实时采集标准 LeRobot v2.1 并自动落盘 `meta/calibration.json` 与 `meta/sync_audit.jsonl` → 一键调用本地 `RoboData` 体检获 `0 问题`全绿 → 现场热切换至 14-DOF ALOHA 2 双臂三摄 → 注入 C3 `SIGKILL` 写盘强杀进入 `QUARANTINED` → 一键隔离恢复，已提交剧集 100% 完好。*

> **v0.4.1 新增多流时间同步与手眼空间标定套件**：
> - **软对齐双阈值时间同步引擎**：内置 `ApproximateTimeSynchronizer` 与多路异步 USB 线程采集；`≤ 15 ms` 理想绿灯，`15–80 ms` 保留珍贵真机轨迹并标 `DEGRADED`、逐帧记入 `meta/sync_audit.jsonl` 供下游 `RoboData` 审计，`> 500 ms` 触发掉流告警；
> - **Eye-to-Hand & Eye-in-Hand (`AX=XB`) 空间标定**：仿真模式零手动自动导出 MuJoCo 精确真值内/外参（`0.00 px`），并支持驾驶舱 / MCP 一键跑**虚拟 ChArUco 标定板反解自检**（实测 Eye-to-Hand `1.82 mm / 0.10°`、Eye-in-Hand `AX=XB` `0.47 mm / 0.14°`）；真机提供可打印 ChArUco PNG 与 `~/.robocollect/calibrations/` 跨会话持久化；
> - **8 项班前体检与 3D 相机视锥体**：新增 `time_sync_health` + `spatial_calibration_ready`（支持一键开启 `Strict Calib & Sync Gate` 硬拦截 `HTTP 409`），3D 数字孪生实时渲染天蓝（固定机位）/ 琥珀（腕部随动）相机视锥体。

```bash
# 零硬件 3 分钟上手（不强绑重型物理引擎或 OpenCV）
pip install "robocollect-station[web]"
robocollect serve                             # 自动打开 http://127.0.0.1:8764 暗黑旗舰驾驶舱

# 加上真实 MuJoCo 三机械臂物理引擎（Franka Panda / SO-ARM100 / ALOHA 2）与官方 MCP Server
pip install "robocollect-station[web,sim,mcp]"
robocollect mcp                               # 供 Claude Desktop / Cursor / Antigravity 直连
```

<details>
<summary>展开：分层依赖安装、纯命令行压测/混沌回归与 Windows/macOS 双击启动器</summary>

核心 CLI 仅依赖 `numpy`、`pyarrow`、`av`、`pillow`、`psutil`（CI 在 Python 3.10–3.12 每日检验裸 CLI 不依赖 `fastapi`/`cv2`/`gymnasium`/`mcp`）：

```bash
pip install robocollect-station                 # 仅核心 CLI：合成双臂 + verify-chaos + bench + record
pip install "robocollect-station[web]"          # + FastAPI & React 19 / uPlot 边缘驾驶舱
pip install "robocollect-station[web,camera]"   # + 本机 USB / 笔记本摄像头适配器
pip install "robocollect-station[web,sim]"      # + 真实 MuJoCo 三臂引擎 (Franka Panda / SO-ARM100 / ALOHA 2) + Gymnasium
pip install "robocollect-station[mcp]"          # + 官方 MCP Server (stdio + --attach 实时联动驾驶舱)
```

纯命令行验证命令：

```bash
robocollect doctor --json                                                # 检查环境、适配器、存储插件与下游 RoboData CLI
robocollect verify-chaos --json                                          # 8 秒跑完 C1–C6 全部 6 项确定性混沌回归
robocollect bench --duration 30 --fps 30 --width 640 --height 480        # 30 秒双路 640×480@30Hz 持续稳态压测
robocollect record --adapter mujoco_arm --env-id franka_panda --duration 3 --output-dir ./demo_panda
```

`launchers/` 目录内置 Windows（`.bat`）与 macOS（`.command`）双击脚本，开箱直启浏览器驾驶舱。

</details>

---

## 一、为什么不能只靠“写个采集脚本”或现有遥操向导？

做真机数采时，下面 4 类翻车几乎每个团队都踩过：

1. **录完才发现前戏没过关**：硬盘只剩 50 MB、目标路径挂了软链接导致下游加载器报错、或者本机 `libx264` 缺编解码器——没有硬门禁，操作员忙活半小时全白干。
2. **采集线程和视频编码挤在同一进程里**：硬盘一旦变慢，H.264 编码和图像帧队列把父进程内存一路推到数 GB 触发 OOM；一旦写盘崩溃，连带整个采集界面和硬件连接一起炸掉。
3. **写到一半崩了，把之前录好的 50 条一起带走**：直接往正式数据集目录追加写入，一旦中途强退或断电，`episodes.jsonl`、`info.json` 与残缺 `.mp4` 错位，整批数据报废。
4. **口头说“我们采集很稳”，但拿不出自证手段**：没有确定性的故障注入与压测回归，改两行代码后有没有引入内存泄漏、丢帧或队列阻塞根本不知道。

| 平时怎么选 | 自写采集脚本 | ROS 2 `rosbag2` | `LeRobot CLI` / `leLab` / `phosphobot` | **RoboCollect Station（MIT）** |
| :--- | :--- | :--- | :--- | :--- |
| **班前硬门禁** | 无，靠人工目视 | 无硬件/编码门禁 | 基础连接检查 | **8 项班前自检 + 配置指纹绑定，未过体检后端 `HTTP 409` 硬拦** |
| **写盘隔离与防 OOM** | 单进程同步写，易 OOM | 依赖本地缓冲，无帧级背压控制面 | 面向入门遥操向导，无隔离写盘控制面 | **独立 `spawn` 写盘子进程 + 固定上限 64 帧有界 IPC 队列 + 显式 `DEGRADED`** |
| **写盘崩溃保护** | 残文件污染正式目录 | 易留未封尾损坏 `.mcap`/`.db3` | 崩溃易导致元数据行数失配 | **Staging + `wal.json` 原子提交；崩溃自动迁入 `.robocollect_quarantine/` 零污染** |
| **故障自证与回归** | 无 | 需手工模拟 | 无内置混沌回归 | **内置 `C1–C6` 一键混沌沙盒 + `verify-chaos` 6/6 + `bench` 稳态门禁** |
| **扩展与长期防烂** | 改新机械臂/格式改一片 | 强绑 ROS 生态 | 耦合特定硬件/格式 | **四层插件协议（`entry_points`）+ AST 依赖守卫 + 全仓生产文件 `<=300` 行** |
| **AI Agent 协同** | 无 | 无 | 无 | **官方 `robocollect mcp`（8 工具 + `--attach` 驱动 UI）直连 `robodata mcp`（12 工具）** |

---

## 二、系统架构与四层可插拔设计

不造过度抽象的事件总线，只把真正会变的 4 个维度收口为清晰协议层，中间由薄编排内核 `engine/` 调度，并和下游 [RoboData Workbench v2.6.0](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform) 组成完整数据流水线：

![RoboCollect Station × RoboData Workbench 系统架构与双 MCP 协同全景图](docs/assets/robocollect-architecture.png)

1. **8 项班前体检强门禁（`preflight/`）**：逐项检验适配器探活、高精度单调时钟（`perf_counter_ns`）、无软链可写目录、磁盘余量、PyAV H.264 编解码回环、帧率预算、多路时间同步与手眼标定就绪；指纹绑定 `(adapter_id, fps, output_dir, camera_keys, sink_id)`——改任务文案不误废体检，换硬件/环境/帧率强制重检。
2. **独立 `spawn` 写盘子进程 + 崩溃零污染（`engine/` + `sinks/`）**：主进程专注恒定节拍采样、状态机与预览；PyAV H.264 `yuv420p` 编码、PyArrow Parquet、`meta/episodes_stats.jsonl` 与 `sha256sums.json` 全部在独立子进程内流式完成。先写 `.robocollect_staging/<run_id>/`，停录后在文件锁下原子提升；中途崩溃或 `SIGKILL` 立刻转入 `QUARANTINED`，一键隔离恢复且已提交剧集 100% 完好。
3. **一键混沌故障注入台（`faults/`）**：浏览器和 CLI 共用同一套钩子管道——`C1` 相机断连自愈、`C2` 慢盘 80 ms/帧有界背压、`C3` 写盘进程 `SIGKILL` 崩溃隔离、`C4` 模拟低磁盘硬拦体检、`C5` 主动注入 `+0.45s` 时钟跳变与关节毛刺（专供验证下游 `RoboData` 质检精准检出）、`C6` 末集原子撤销。
4. **零核心修改扩展硬件与存储格式（`examples/`）**：所有适配器与存储格式均通过 `importlib.metadata.entry_points` 动态发现；仓库自带端到端跑通跨进程 IPC 的外部插件示例：[custom_adapter_plugin.py](examples/custom_adapter_plugin.py)（自定义 6-DOF 机械臂）与 [custom_jsonl_sink.py](examples/custom_jsonl_sink.py)（自定义 JSONL 存储后端），详见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。
5. **反腐化质量契约（[CONSTRAINTS.md](CONSTRAINTS.md)）**：不是口头规范，而是由 [test_architecture_constraints.py](tests/test_architecture_constraints.py) 在每次测试与 CI 自动拦截——全仓生产 `.py/.ts/.tsx` 严格 `<= 300` 行、Ruff 严格规则（`C901 <= 10`）0 错、`mypy` 强类型（56 文件）0 错、`vulture` 0 死代码、AST 依赖方向校验、0 硬编码个人路径、0 未批准抑制注释。

---

## 三、本机实测数据：30 秒持续压测与真实 MuJoCo + RoboData 联调

![RoboCollect Station v0.3.0 30 秒持续压测与优化前后实测对比图](docs/assets/robocollect-bench-30s.png)

### 1. 30 秒持续稳态压测（`2× 640×480 @ 30 Hz`，12-DOF）

测试环境：Windows 11，Python 3.12.16，命令：`robocollect bench --duration 30 --fps 30 --width 640 --height 480`

| 实测指标 | 冷启握手与统计优化前（10 s 基线） | **`v0.3.0` 30 秒持续实测** | 自动化门禁 |
| :--- | ---: | ---: | :--- |
| 写入帧数 / 丢帧数 | 275 / 25 | **901 / 0** | 0 丢帧 |
| 实测稳态帧率 | 27.49 Hz | **30.02 Hz** | 30.0 Hz |
| 有界 IPC 队列峰值（上限 64） | 64（饱和） | **1** | < 64 |
| 单步采集延迟（P50 / P95 / P99） | 0.89 / 1.52 / 3.02 ms | **1.33 / 4.31 / 5.70 ms** | P99 < 33.3 ms |
| 主进程峰值内存（RSS） | 181.28 MB | **67.19 MB** | 有界 |
| 写盘子进程峰值内存（30 s 净增长） | 83.09 MB（+0.18 MB） | **86.68 MB（+0.18 MB）** | < 350 MB，恒定 |

### 2. 真实三机械臂 MuJoCo 物理引擎 + 下游 `RoboData Workbench v2.6.0` 跨仓验收

- **DeepMind `mujoco_menagerie` 三款主流具身机械臂 + 零外网程序化兜底**：内置 **Franka Emika Panda**（7-DOF + 夹爪 + `cam_front`/`cam_wrist` 眼在手上双摄，5-DOF 竖直阻尼最小二乘 Jacobian IK 抓取精度 `0.9 mm`）、**SO-ARM100**（6-DOF 桌面臂，对齐下游 RoboData SO-101，抓取精度 `0.5 mm`）与 **ALOHA 2 双臂 ViperX 300s**（14-DOF + `cam_high`/`cam_left_wrist`/`cam_right_wrist` 三摄协同）；支持鼠标在 Three.js 3D 视口直接拖拽末端 IK 目标球（`Shift+拖拽`调 Z 轴）与浏览器 **WebGamepad 手柄遥操**，并自带离线程序化 MJCF 兜底保证 CI 与断网环境零依赖可用。
- **全仓质量门禁实测（`v0.4.0`）**：Ruff `0`、`mypy`（56 文件）`0`、`vulture` `0`、Pytest **29/29（覆盖率 ≥ 85%）**、`verify-chaos` **6/6**、前端 `tsc`/`knip` `0` + Vitest **6/6（86.03% 行 / 84.4% 函数 ≥ 80%）**、Playwright 真实 Chrome E2E **3/3 全绿（Live Synthetic C1–C6、Live MuJoCo + RoboData QC、GitHub Pages 3D 沙盒，0 控制台报错）**。

---

## 四、AI Agent 原生控制面（双 MCP 串联采集与质检）

同时挂载 **`robocollect mcp`**（8 个领域工具）与 **`robodata mcp`**（12 个领域工具）后，你可以直接用自然语言让 Claude Desktop / Cursor / Antigravity 完成「选仿真环境 → 班前体检 → 录片 → 23+1 质检与 3D 轨迹分析 → 导出 LeRobot v3.0」或现场演示故障恢复：

```json
{
  "mcpServers": {
    "robocollect": { "command": "robocollect", "args": ["mcp"] },
    "robodata": { "command": "robodata", "args": ["mcp"] }
  }
}
```

> **实时联动浏览器驾驶舱模式**：先启动 `robocollect serve`，再把上面 `args` 改为 `["mcp", "--attach", "http://127.0.0.1:8764"]`，AI 每调用一次体检、开录、C3 强杀或恢复，你面前的浏览器界面都会实时同步变化。

<details>
<summary>展开：RoboCollect MCP 8 个领域工具清单与双 MCP 真实 stdio 联调实测记录</summary>

| 工具名 | 权限标注 | 核心职责与安全护栏 |
| :--- | :--- | :--- |
| `get_session_status` | `readOnly` | 查看状态机、适配器、体检摘要、遥测指标、已提交剧集与隔离记录 |
| `list_capabilities` | `readOnly` | 列出已装扩展、可用硬件/MuJoCo 适配器（含 `env_options`）、存储插件与 RoboData CLI |
| `configure_session` | `mutate` | 切换 `adapter_id` / `env_id` / `sink_id` / `fps` / `task_prompt` / `output_dir` 或发送遥操微调 |
| `run_preflight` | `idempotent` | 运行 8 项硬件、IO 与同步标定班前门禁（`IDLE -> ARMED`） |
| `record_episode` | `mutate` | 默认 `mode='timed'` 定长安全录制自动原子提交（防止 AI 忘停）；也支持 `start`/`stop` 供故障演练 |
| `chaos_control` | `destructive` | 配置 C1–C5 故障开关，或触发 C3 写盘子进程 `SIGKILL`（**强制 `confirm=True`**） |
| `recover_or_discard` | `destructive` | 隔离恢复崩溃暂存（`recover`），或原子撤销最新剧集（`discard_last`，**强制 `confirm=True`**） |
| `run_verification` | `readOnly` | 在隔离临时目录运行 6/6 混沌回归（`chaos`）或持续稳态压测（`bench`） |

**双 MCP 真实 `stdio` 联调实测结果（`v0.4.0 × v2.6.0`）**：
1. `robocollect mcp` 驱动 MuJoCo `franka_panda` 双摄机械臂录出 **36 帧**标准 LeRobot v2.1（`cam_front` + `cam_wrist`）；
2. `robodata mcp` 接手识别 `lerobot`，跑 23+1 质检获 **`passed=True, mean_score=100.0, flagged=0`**，提取 36 点 3D 空间轨迹，带 `confirm=True` 导出 `LeRobot v3.0`；
3. `robocollect mcp` 打开 C5 注入坏片 → `robodata mcp` 实时检出 `['signal_step_spike', 'timestamp_interval']`。

</details>

---

## 五、旗舰暗黑工作站实拍与底层硬核工程取舍

**1. Franka Emika Panda（7-DOF）— Three.js 3D 数字孪生 + 真实 MuJoCo 双摄（含 Eye-in-Hand 腕部视角）+ `RoboData` 0 问题全绿交接**
![RoboCollect Station v0.4.0 Franka Panda 3D 数字孪生与真实 MuJoCo 双摄采集](docs/assets/cockpit-panda-live.png)

**2. ALOHA 2 双臂 ViperX 300s（14-DOF）— 三路同步相机（`cam_high` + 左/右腕摄）+ 双臂 3D 孪生与 14 轴遥测**
![RoboCollect Station v0.4.0 ALOHA 2 双臂三摄工作站](docs/assets/cockpit-aloha-bimanual.png)

**3. SO-ARM100（6-DOF）英文工作站 + C3 `SIGKILL` 崩溃隔离审计回执（`1 quarantined`、已提交剧集 100% 完好）**
![RoboCollect Station v0.4.0 SO-ARM100 英文工作站与崩溃恢复](docs/assets/cockpit-dark-en.png)

**4. GitHub Pages 零安装浏览器 3D 沙盒 — 无需安装 Python 直接拖拽 3D IK 目标球体验完整状态机与 C1–C6 混沌沙盒**
![RoboCollect Station v0.4.0 GitHub Pages 零安装 3D 交互沙盒](docs/assets/pages-static-demo.png)

<details>
<summary>展开：开发与真机压测中解决的 8 个真实底层系统坑（附源码直达）</summary>

| 真实踩坑 | 表面现象 | 根因与工程解法 | 源码 |
| :--- | :--- | :--- | :--- |
| **Windows 15.6 ms 时钟粒度** | `time.monotonic_ns()` 测 2 ms 间隔返回 `0.0`，班前时钟检查误挂 | 全面改用 `time.perf_counter_ns()`（底层 QPC 亚微秒精度） | [preflight/checks.py](robocollect/preflight/checks.py) |
| **冷启队列饱和与内存飙升** | 双路 640×480 开录首秒队列顶满 64/64、丢 25 帧、父进程飙至 181 MB | 子进程加 `ready` 握手后再启采样时钟 + 图像统计改 4× 步长 `float32`，队列峰值降至 `1/64`、0 丢帧 | [engine/writer_ipc.py](robocollect/engine/writer_ipc.py) · [sinks/video_encoder.py](robocollect/sinks/video_encoder.py) |
| **强杀子进程后解释器卡死** | C3 `Process.kill()` 后父进程退出时 `atexit` 卡死在 `Queue` 后台喂数线程 | 关停路径显式调用 `cancel_join_thread()` + `close()` + `_closed` 守卫 | [engine/writer_ipc.py](robocollect/engine/writer_ipc.py) |
| **MuJoCo 多摄离屏渲染慢 6–8×** | 高面数 CAD 机械臂双/三摄默认 MSAA + 阴影仅 1.8–12 FPS | 关闭 `offsamples=0`/`shadowsize=0` 及 `mjRND_SHADOW`/`mjRND_REFLECTION`，提速 6–8×（Panda 61 FPS、SO-100 98 FPS）并保持清晰 CAD 材质 | [adapters/mujoco_arms/scene_builder.py](robocollect/adapters/mujoco_arms/scene_builder.py) · [adapter.py](robocollect/adapters/mujoco_arms/adapter.py) |
| **适配器限频与采集时钟失配** | 适配器自限 20 Hz 但采集循环按 30 Hz 写时间戳，被下游 `RoboData` 当场抓出 `timestamp_interval` 异常 | 统一以 `adapter.info().fps` 作为录制节拍、遥测预算与 LeRobot 元数据单一真源，实录 `RoboData` 0 异常全绿 | [engine/session.py](robocollect/engine/session.py) |
| **MuJoCo 跨线程 OpenGL 崩溃** | FastAPI 线程池打开 MuJoCo 后，WS 预览或关停触发 Windows Access Violation | 引入专用单线程 `ThreadPoolExecutor(max_workers=1)` 绑定全部 GL 调用，并在 `open()` 预热全部相机，同时提供无 GPU 服务器 CPU 兜底投影 | [adapters/mujoco_arms/adapter.py](robocollect/adapters/mujoco_arms/adapter.py) |
| **Windows MCP stdio 内核管道死锁** | MCP `stdin` 同步读线程阻塞时，`multiprocessing.spawn` 子进程在 CPython 启动期永久假死 42.6s | `Process.start()` 外层通过 Win32 `SetStdHandle`（64 位 `c_void_p`）临时将 `stdin/stdout` 指向 `os.devnull`，录制耗时降至 `0.89s` | [engine/writer_ipc.py](robocollect/engine/writer_ipc.py) |
| **uPlot 高频遥测重建卡顿** | 10 Hz 推送每次重渲染都销毁重建 Canvas | 改为挂载时实例化一次 `new uPlot()` + 增量 `plot.setData()` + `ResizeObserver` | [TelemetryChart.tsx](frontend/src/cockpit/TelemetryChart.tsx) |

</details>

---

## 六、适用场景

- **适合谁**：在工位上连续录几百条遥操轨迹、需要采集节点本身稳得住（录前 8 项体检、内存有界、写盘进程崩溃可恢复）的个人和小团队；还没有真机，也能先用 MuJoCo 三款机械臂把整条链路跑通。
- **上下游搭配**：RoboCollect 负责稳态采集并原生落盘 LeRobot v2.1；质检、修片、控制滞后对齐和 LeRobot v3.0 导出交给姐妹项目 [RoboData Workbench](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform)，两边通过双 MCP 串起来。
- **规模定位**：专注单机/边缘采集节点的可靠性；多人排班、账号权限和云端上传调度这类产线后台不在范围内。
- **时间同步**：仿真双臂和普通 USB 摄像头输出高精度单调采集时间戳；需要硬件触发同步时，通过 `robocollect.adapters` 插件层接入对应驱动。

## 开源协议

[MIT](LICENSE)
