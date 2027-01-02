# RoboCollect Station

**面向真机遥操的防崩溃数采工位与 1 秒现场质检伴侣（LeRobot / HDF5）。**

**简体中文（默认）** | [English](README.en.md) | [架构设计](docs/ARCHITECTURE.md) | [质量红线](CONSTRAINTS.md) | [更新日志](CHANGELOG.md)

[![CI](https://github.com/MAHONGHAO1/RoboCollect-Station/actions/workflows/tests.yml/badge.svg)](https://github.com/MAHONGHAO1/RoboCollect-Station/actions/workflows/tests.yml)
[![Python 3.10–3.12](https://img.shields.io/badge/python-3.10--3.12-blue.svg)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Downstream](https://img.shields.io/badge/Downstream-RoboData%20Workbench-059669.svg)](https://github.com/MAHONGHAO1/RoboData-Workbench)

连续录几百条真机遥操数据时，最常见的返工不是“没录上”，而是**收工后才发现镜头被遮挡、帧率掉拍、数据全挤在桌面同一角，或者中途崩溃把整块 Parquet 写坏**。

RoboCollect Station 提供两条互补用法：

1. **零侵入伴侣监工（`robocollect watch`）**：不改你现有的录包脚本，以 **100% 只读** 方式监听 `LeRobot v2.1 / v3.0` 或按条落盘的 `HDF5` 目录，每条落盘后秒级亮出红/黄/绿灯、给出具体扣分原因，并在 8×8 物理桌面热力图上标出下一条该把物体摆到哪里。
2. **防崩溃自管工位（`robocollect serve` / `shift` / `export --v3`）**：8 项班前体检门禁、独立写盘子进程与有界队列、六阶段 `fsync` + WAL 原子提交、红灯暂存拦截（`REVIEW_PENDING`），收工后经 `robocollect verify` 校验导出标准 `LeRobotDataset v3.0`。

![RoboCollect Watch 监听真实 SO-100 50 条物理采集数据](docs/assets/watch-real-so100-dark.png)
*真实物理 SO-100 数据集 `so100_sweet_pick`（50 条真机轨迹、含 39 段实拍视频，图中为第 49 集俯拍画面）伴侣监工实拍：49 绿 / 1 黄 / 0 红（0% 红灯误报），内置正运动学还原 66% 桌面覆盖热力图并标出左后角冷区（红框 ★），单条质检 16 ms，原目录 0 字节改动。*

---

## 快速开始

> 当前 PyPI 稳定包仍为 `v0.4.1`；`v0.5.0` 发版后 PyPI wheel 会内置预编译前端静态包。发版前从 `main` 体验时：**纯 CLI 模式**可直接 `pip install git+...`（无需 Node.js）；**浏览器看板模式**（`watch` / `serve`）需克隆仓库并构建一次前端产物（`robocollect/_frontend_dist/` 不入 Git，仅在 release 时打包）。

### 1. 伴侣监工模式（保留现有录包器，原目录绝对只读）

**纯终端只读监工（无需 Node.js，一行安装）：**

```bash
pip install "robocollect-station @ git+https://github.com/MAHONGHAO1/RoboCollect-Station.git"
# 监听按条 HDF5 目录时改为 robocollect-station[formats]
robocollect watch ./path/to/your_dataset --headless
```

**浏览器实时看板（红绿灯 + 8×8 热力图 + 抽帧预览）：**

```bash
git clone https://github.com/MAHONGHAO1/RoboCollect-Station.git
cd RoboCollect-Station
pip install -e ".[web]"   # 监听 HDF5 目录改为 ".[web,formats]"
cd frontend && npm ci && npm run build && cd ..
python scripts/sync_frontend_dist.py
robocollect watch ./path/to/your_dataset
```

所有质检账本与覆盖率缓存默认写入 `~/.cache/robocollect/watch/<hash>/`，绝不修改、重命名或删除被监听目录中的任何文件。

### 2. 防崩溃工位采集与校验导出

```bash
# 接上面源码目录，补装 USB 相机与官方 LeRobot 适配/校验依赖
pip install -e ".[web,camera,lerobot]"

# 启动工位看板（默认端口 8764；Web 快捷键 Space / ← / Enter 全平台通用）
robocollect serve --output-dir ./shift_run

# 或命令行连续作业循环（无需前端构建，含 writer 预启动；CLI 终端按键目前仅 Windows 生效）
robocollect shift --output-dir ./shift_run --task "pick_cup"

# 收工前做不变量校验，并过滤红灯轨迹导出标准 LeRobot v3.0
robocollect verify ./shift_run --json
robocollect export ./shift_run -o ./shift_v3 --v3 --exclude-red --json
```

<details>
<summary>全部可选依赖组与源码安装</summary>

核心 CLI 仅依赖 `numpy`、`pyarrow`、`av`、`pillow`、`psutil`（零 `RoboData` 运行时依赖）；本地克隆仓库后可用 `pip install -e ".[<extra>]"` 或 `uv sync --extra <extra>`（若启用 `[web]` 浏览器界面，请先执行一次 `cd frontend && npm ci && npm run build && cd .. && python scripts/sync_frontend_dist.py`）：

```bash
pip install -e .                      # 纯核心 CLI：record / verify / export / bench / verify-chaos
pip install -e ".[web]"               # FastAPI + 工位/监工前端看板
pip install -e ".[web,camera]"        # 附加 OpenCV USB 摄像头异步采集
pip install -e ".[web,formats]"       # 附加 h5py，支持监听按条 HDF5 目录
pip install -e ".[web,lerobot]"       # 附加 lerobot + datasets + pandas（真机适配与 v3 官方加载校验）
pip install -e ".[web,sim]"           # 可选零硬件 MuJoCo 演示沙盒（robocollect serve --demo）
pip install -e ".[mcp]"               # 可选低频运维 MCP Server（8 工具）
```

</details>

---

## 核心能力

### 1. 1 秒 5 项现场质检与红灯闸门

每条轨迹落盘后在纯 CPU 上完成 5 项确定性检查，配合浏览器原生提示音与可选语音播报：

- **同步与完整性**：丢帧率、连续缺口、帧数过短、多路相机时间戳偏移。
- **抽帧视觉检查**：黑屏、冻帧（最大像素差抗广角误报）、镜头大面积遮挡、明显失焦与严重过曝/欠曝。
- **传感器信号**：NaN/Inf、自动识别弧度/角度量纲的关节飞点、关节长时间卡死。
- **示教运动质量**：首尾发呆占比、轨中明显停顿、剧烈高频抖动。
- **批次覆盖与冲突**：新增 8×8 桌面覆盖贡献、同阶段同位姿多模态动作相反冲突预警。

自管录包触发红灯时进入 `REVIEW_PENDING` 暂存态，正式数据集保持未污染；操作员可按 `←` 一键作废重录，或填写原因按 `Enter` 人工强行放行并写入旁路审计账本。

### 2. 三级物理桌面覆盖率导航（8×8）

拒绝向采数员展示难以理解的抽象降维图，按数据条件自动落到物理桌面坐标：

1. **自带末端 XY 坐标**：直接投影到 8×8 桌面网格。
2. **主流臂内置轻量正运动学**：无末端坐标时自动识别 SO-100/101、Franka、ALOHA 关节角（自动兼容角度制/弧度制与带前缀通道名）计算桌面落点。
3. **未知机械臂**：提供底座朝向/伸展扇区视图，并支持在看板里直接读取机械臂实时位姿完成 **10 秒标四角** 桌面边界标定。

![RoboCollect Station 自管工位界面](docs/assets/station-workstation-dark.png)
*自管工位模式：顶部 8 项班前体检门禁，左侧大字红绿灯与多路相机墙，右侧基于 `chroma.js` Lab 感知色阶的 8×8 桌面覆盖导航、录制控制与混沌故障测试开关。*

### 3. 防崩溃写入与 `LeRobot v3.0` 导出链路

- **写盘进程隔离**：主进程只做采样、状态机与预览；H.264 编码、Parquet 写入与校验和计算在独立 `spawn` 子进程内通过 64 帧有界队列运行。
- **分级丢帧策略**：丢帧率 `<= 1%` 且连续缺口 `<= 2` 帧时补位并写入 `meta/sync_audit.jsonl`；超限自动拒收隔离，杜绝时间戳与视频帧错位。
- **六阶段原子提交**：先写 `.robocollect_staging/<run_id>/` + `fsync` + `wal.json`，停录后加锁原子提升并更新增量 `sha256sums.json`；写盘崩溃自动转入 `QUARANTINED`，启动自动幂等前滚与孤儿清扫。
- **官方 `LeRobot v3.0` 导出**：`robocollect export --v3` 先跑 `robocollect verify` 门禁，支持 `--exclude-red` / `--exclude-filled` 过滤，输出带 `q01..q99` 分位数与标准 pandas 索引 `meta/tasks.parquet` 的 v3.0 数据集，装有 `lerobot` 时自动跑官方 `LeRobotDataset` 加载校验。

---

## 实测数据（全部本地真实复跑，无估算）

### 1. 真实公开数据集 `robocollect watch` 校准结果（57 条真实轨迹）

| 数据集 | 格式与硬件 | 轨迹数 | 绿 / 黄 / 红 | 实测表现 |
| :--- | :--- | ---: | :---: | :--- |
| `so100_sweet_pick` | LeRobot v2.1 · 真机 SO-100（角度制） | 50 | **49 / 1 / 0** | **0% 红灯误报**，39 段真视频 0 视觉误报，内置 FK 还原 **66%** 桌面覆盖，原目录 **0 字节改动** |
| `wuji_lerobot_v3` | LeRobot v3.0 分片 | 2 | **2 / 0 / 0** | 100% 绿灯，正确解析 v3.0 片段时间戳与任务名 |
| `aloha` | 按条 HDF5 · 真人遥操 | 5 | **5 / 0 / 0** | 100% 绿灯，无误杀 |

### 2. 官方 `lerobot==0.7.1` 真实互操作实测（Windows 11, Python 3.12, PyTorch CPU）

| 实测项 | 实测结果 | 关键观察 |
| :--- | :--- | :--- |
| `robocollect export --v3` → 官方 `LeRobotDataset` 加载 | **通过（0 告警）** | `official_loader_checked=true`、`official_loader_passed=true`；精确还原自然语言 `sample["task"]`、`observation.images.*` 形状 `[3, 240, 320]` 与 `q01..q99` 分位数 |
| 官方 `DataLoader` + 1 步 PyTorch 训练 | **通过** | 真实前向/反向/参数更新无报错（`loss=0.267`，Windows 缺少系统 FFmpeg DLL 时 `torchcodec` 自动回退 `pyav`） |
| 监听运行中的 `lerobot==0.7.1`（默认配置） | **0 崩溃，切为 `awaiting_flush`** | `DatasetWriter` 在触发 `100 MB` 切分或调用 `finalize()` 前不写 Parquet Footer（读盘报 `Parquet magic bytes not found`）；调用 `finalize()` 后 Watch 立刻检出全部轨迹 |
| 监听运行中的 `lerobot==0.7.1`（极小分片切分） | **早于 `finalize()` 检出前 1 条** | 调小 `data_files_size_in_mb` 且 `metadata_buffer_size=1` 后，第 `k` 条开写时会封口第 `k-1` 条的 Parquet，Watch 实测可在会话结束前实时出灯（滞后 1 条） |

### 3. 30 秒持续压测与可靠性门禁

测试环境：Windows 11，Python 3.12，双路 `640×480 @ 30 Hz` RGB + 12-DOF：

| 指标 | 实测值 | 门禁 |
| :--- | ---: | :--- |
| 写入帧 / 丢帧 | **901 / 0** | 0 丢帧 |
| 稳态帧率 / 队列峰值 | **30.02 Hz** / **1 / 64** | 30 Hz / `< 64` |
| 单步延迟 P50 / P95 / P99 | **1.33 / 4.31 / 5.70 ms** | P99 `< 33.3 ms` |
| 写盘子进程 RSS 增长 | **+0.18 MB**（86.68 MB 峰值） | 有界不漂移 |
| 混沌故障注入 `verify-chaos` | **6 / 6 通过**（C1 断连、C2 背压、C3 强杀隔离、C4 低盘拦截、C5 故障注入、C6 原子撤销） | 全绿 |
| 跨平台 CI（Ubuntu / Windows / macOS-15） | **8 / 8 通过**（Python 覆盖 `~88%`、前端覆盖 `86%`、Playwright 零 Mock E2E 0 报错） | 全绿 |

---

## 已知限制（Known Limitations）

1. **发版 `v0.5.0` 前仍待真机 2 小时连续浸泡**：当前包版本保持 `0.4.1`。`lerobot_robot` 真机适配器与 `robocollect shift` 已通过假总线回归与真实数据回放校准，但尚未在实体机械臂上完成连续 2 小时浸泡测试；完成真机浸泡后再升版 `0.5.0` 发布 PyPI。
2. **监听 `lerobot-record`（v3.0）的实时性边界**：经 `lerobot==0.7.1` 实测，上游默认把整段会话写入同一个未封口的 `data/chunk-000/file-000.parquet`，在文件达到 `100 MB` 或结束时执行 `finalize()` 前无 Parquet Footer（这也是上游中途崩溃易丢整块数据的原因）。在此期间 `robocollect watch` 会安全提示等待刷盘、绝不抢读崩溃，并在刷盘/收工后立刻逐条出分；若需要每录完 1 条在 1 秒内即时拦截，请直接使用 `robocollect serve` / `robocollect shift` 自管采集，或监听按条落盘的 `LeRobot v2.1` / `HDF5` 目录。
3. **上游 `lerobot==0.7.1` 依赖与批量编码坑**：裸装 `pip install lerobot` 不含 `datasets` 与 `pandas`（安装 `robocollect-station[lerobot]` 已自动补齐）；此外上游 `0.7.1` 设置 `batch_encoding_size > 1` 在未刷新 metadata 前会触发上游自身 `TypeError`，建议保持 `batch_encoding_size=1`。
4. **范围边界**：跨天合包、物理轨迹修复、VLM 3×3 预标注与无监督队列清洗交给下游姐妹项目 **[RoboData Workbench](https://github.com/MAHONGHAO1/RoboData-Workbench)**。内置的 3 臂 MuJoCo 仿真与 Three.js 3D 视口已冻结为 `--demo` 零硬件体验与 CI 测试桩；可选 `robocollect mcp`（8 工具）仅用于低频运维编排，不介入实时伺服环。

## 开源协议

[MIT](LICENSE)
