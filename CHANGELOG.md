# 变更记录

本文件按「新增」「调整与优化」「修复」「移除」四栏记录每个版本的实际变动，未发生的栏目不列出。

## 未发布

### 新增
- 新增数据集不变量校验器 `robocollect verify`，并将 `verify-chaos` 全场景接入校验门禁与独立验收测试。
- 新增分级丢帧策略（`drop_policy`）：丢帧率 ≤1% 且连续缺口 ≤2 帧时补位并写入副文件审计，超限自动拒收并转入隔离区，避免时间戳与视频帧错位。
- 新增六阶段防崩溃两阶段原子提交协议：`fsync` 落盘、WAL 幂等前滚恢复、启动孤儿文件清扫与增量 `sha256sums.json`（提交耗时不随数据集规模线性增长）。

### 调整与优化
- 战略收敛：内置 MuJoCo 仿真与 3D 视口降级并冻结为零硬件演示沙盒与 CI 回归测试桩，停止作为仿真采集产线扩张；主线聚焦真机防崩溃工位（`v0.5`）及边录边检、空间覆盖率实时导航与零侵入目录监工伴侣模式（`v0.6`）。
- 精简中英文 README 首屏叙事并统一写作口径；下游联动链接统一指向 `RoboData-Workbench`。

### 修复
- 加固 `mcp_server` 边界：遥操控制硬限定仅允许仿真/合成适配器、定时录制改为 0.2s 短间隔轮询并遇隔离/停止自动早退、校验命令输出路径拦截 `..` 与 UNC 穿越。
- CI 前端 E2E 任务补装 `[camera]` 可选依赖；未安装 OpenCV 时相机接口返回 `HTTP 503` 而非抛出未捕获异常。

### 移除
- 删去 README 冗余的免责段落与堆叠括号说明。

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
