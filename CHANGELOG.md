# 变更记录

本文件按「新增」「调整与优化」「修复」「移除」四栏记录每个版本的实际变动，未发生的栏目不列出。

## 未发布

### 新增
- **1 秒现场质检核（`robocollect/qc/`）**：零 `RoboData` 运行时依赖纯 NumPy 实现，每条落盘后秒级输出红/黄/绿灯与具体原因（同步丢帧、抽帧视觉黑屏/冻帧/遮挡/失焦/过欠曝、传感器飞点/卡死、发呆/抖动、覆盖贡献与动作冲突）。
- **三级物理桌面 8×8 覆盖率导航**：支持末端 XY、SO-100/101 / Franka / ALOHA 内置轻量正运动学、底座扇区与网页 10 秒实时位姿标四角，直观标出冷区目标。
- **零侵入伴侣监工模式（`robocollect watch <dir>`）**：100% 只读监听 `LeRobot v2.1`、`LeRobot v3.0` 分片与按条 `HDF5` 目录，内置文件稳定度守卫，质检账本与覆盖状态独立写入 `~/.cache/robocollect/watch/`。
- **自管红灯暂存闸门（`REVIEW_PENDING`）**：写盘子进程两步握手（`staged -> commit/defer`），红灯默认拦截于暂存区支持 `←` 一键作废重录或 `Enter` 留痕强行放行。
- **Wave 2 真机连续作业与标准导出**：新增可选 `lerobot_robot` 双路相机适配器、`robocollect shift` 连录循环与 writer 预启动、以及经 `verify` 门禁过滤导出标准 `LeRobotDataset v3.0` 的 `robocollect export --v3`（支持 `--exclude-red` / `--exclude-filled`）。
- **数据集不变量校验与可靠性底座**：新增 `robocollect verify`、分级丢帧策略（`drop_policy`）、六阶段 `fsync` + WAL 两阶段防崩溃提交、启动孤儿清扫与增量 `sha256sums.json`。

### 调整与优化
- **工位前端重构与精修**：全新大字号 `StationWorkstation` / `WatchWorkstation` 首屏（含浏览器原生提示音与可选语音播报），接入 `motion` 弹簧微交互（遵循 `prefers-reduced-motion`）与 `chroma.js` Lab 感知 8×8 热力图色阶及图例；旧 3D 驾驶舱与 MuJoCo 仿真冻结移至 `--demo`。
- **中英文 README 重写**：移除过时 3D 主卖点与模板腔，全面切换为真机 `robocollect watch` 实拍图、实测性能表、官方 `lerobot==0.7.1` 互操作记录与明确的已知限制说明。
- **`[lerobot]` 与 `[formats]` 可选依赖组**：`pyproject.toml` 补齐 `formats`（`h5py`）与 `lerobot`（`lerobot + datasets + pandas`）依赖组并同步 `uv.lock`。

### 修复
- **官方 `lerobot==0.7.1` v3.0 兼容修复**：`export --v3` 写入带标准 `pandas` 命名索引元数据的 `meta/tasks.parquet`（避免官方 `LeRobotDataset` 读出数字任务名）、剔除 v2.1 残留字段消除 `DatasetInfo` 告警、补齐 `meta/stats.json` `q01..q99` 分位数，并兼容读取历史 `__index_level_0__` 任务表。
- **真实 SO-100 / v3.0 / ALOHA 阈值校准**：新增关节角度/弧度自动量纲识别（修复 50/50 角度制飞点误报）、同阶段时间窗动作冲突检测（修复往返抓取误报）以及最大像素差冻帧判定（修复广角镜头误报）。
- **伴侣模式与导出边界修复**：修复伴侣轮询并发重复记账、v3.0 视频按时间戳切片抽帧、`export --exclude-filled` 列表兼容、`mcp_server` 安全边界与未装 OpenCV 时返回 `HTTP 503`。

### 移除
- 删去 README 过时的 3D 数字孪生首屏叙事与冗余堆叠说明。

## v0.4.1（2026-12-16）

### 新增
- 多流软对齐时间同步引擎，逐帧落盘 `meta/sync_audit.jsonl`。
- Eye-to-Hand 与 Eye-in-Hand `AX=XB` 手眼标定及虚拟 ChArUco 自检。
- 8 项班前体检与 `HTTP 409` 硬门禁；3D 视口相机视锥体实时渲染。

### 修复
- 修复 macOS 工作线程调用 GLFW 触发的 Cocoa 主线程死锁。
- 为缺少 OpenGL 2.0 FBO 的无头环境在 `GymnasiumSimAdapter` 中补上 CPU 投影回退。
- 修正 Windows/macOS CI 环境变量为 `MUJOCO_GL=glfw`。

## v0.4.0（2026-12-16）

### 新增
- 集成 DeepMind `mujoco_menagerie` 三款机械臂（Franka Emika Panda、SO-ARM100、ALOHA 2 双臂）物理仿真。
- Three.js 3D 数字孪生、实时 IK 拖拽目标球与 WebGamepad 手柄遥操；暗黑工作站 UI。

### 调整与优化
- macOS CI Runner 升级至 `macos-15` 镜像，规避旧镜像队列超时。

## v0.3.0（2026-12-15）

### 新增
- 官方 MCP Server（`robocollect mcp`，8 个工具，支持 `stdio` 与 `--attach` 实时驾驶舱代理）。
- 中英文 README、实机演示 GIF、30 秒持续录制压测与 GitHub Pages 3D 交互沙盒；自动化发版工作流。

### 修复
- 修复 Windows 下 MCP `stdio` 子进程管道死锁。
- 修复 `sync_frontend_dist.py` 未把仓库根目录加入 `sys.path` 导致的导入失败。

## v0.2.0（2026-12-15）

### 调整与优化
- 重构为四层 `entry_points` 插件架构，接入代码行数与依赖方向架构守卫，并补齐 MuJoCo 与浏览器端到端验证。

## v0.1.0（2026-12-15）

### 新增
- 首版开源边缘数采控制面，提供写盘进程隔离、有界 IPC、LeRobot v2.1 原子落盘、C1–C6 混沌崩溃恢复测试套件与基础 CI。
