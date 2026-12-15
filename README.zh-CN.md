# RoboCollect Station · 具身智能边缘稳态数采工作台

[English README](README.md) ｜ 与自研 [RoboData Workbench](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform) 组成上下游工具链

**面向具身智能边缘采集的进程隔离、有界内存录制控制面：内置 6 项班前体检门禁、一键混沌故障注入台与标准 LeRobot v2.1 原子落盘。**

开源社区已有面向入门硬件标定与遥操的 Web 工具（如 `huggingface/leLab`、`phosphobot`）。本项目不重复造硬件向导，而是专注解决边缘长录中最容易踩坑的**工程稳态层**：慢盘 IO 背压防 OOM、写盘进程突发崩溃零污染、相机断连显式降级，以及录完直接送入 `RoboData Workbench` 做只读体检与可逆修片。

---

## 3 分钟零硬件上手

```bash
pip install "robocollect-station[web]"
robocollect serve
```

无需任何机械臂，浏览器自动打开 `http://127.0.0.1:8764`：

1. **运行 6 项班前体检（`IDLE -> ARMED`）**：检查适配器探活、高精度单调时钟、输出目录可写且无符号链接、磁盘余量、PyAV H.264 编解码回环与帧率预算；后端硬拦截未过体检的录制请求（`HTTP 409`）。
2. **独立子进程录制标准 LeRobot v2.1**：采集主循环通过有界 IPC 队列向 `spawn` 写盘子进程流式送帧，边录边编码 H.264 `yuv420p` 与 Parquet，经暂存目录计算 `meta/episodes_stats.jsonl` 和 `sha256sums.json` 后原子提交。
3. **一键拨动混沌故障注入（`C1`–`C6`）**：可现场注入相机断连（状态转 `DEGRADED`）、80 ms/帧慢盘背压（实时曲线可见有界队列攀升但写盘进程内存保持平线），或直接强杀写盘子进程（状态转 `QUARANTINED`，一键隔离崩溃暂存且已提交剧集 100% 完好）。
4. **一键送入 RoboData 体检**：点击右侧「一键运行体检」直接调用 `robodata check`：正常剧集 0 报错通过；勾选 `C5` 注入时钟跳变与单帧毛刺后，下游当场精准检出 `timestamp_interval` 与 `signal_step_spike`。

---

## 本机实测数据（2026-12-15）

测试条件：Windows 11，Python 3.12.16，双路 `640×480` 相机 + 12-DOF 双臂 @ 30 Hz 连续录制 10 秒（命令：`robocollect bench --duration 10 --fps 30`）：

| 实测指标 | 冷启握手与图像统计优化前 | 优化后实测（`v0.1.0`） | 门禁要求 |
| --- | --- | --- | --- |
| 写入帧数 / 丢帧数 | 275 / 25 | **300 / 0** | 0 丢帧 |
| 实测达成帧率 | 27.49 Hz | **30.00 Hz** | 30 Hz |
| 有界队列峰值水位（上限 64） | 64 | **1** | < 64 |
| 单步采集延迟（P50 / P95 / P99） | 0.89 / 1.52 / 3.02 ms | **1.03 / 1.95 / 2.62 ms** | < 33.3 ms |
| 主进程峰值内存（RSS） | 181.28 MB | **65.61 MB** | 有界 |
| 写盘子进程峰值内存（10 秒增长） | 83.09 MB（+0.18 MB） | **84.48 MB（+0.13 MB）** | < 350 MB |

确定性混沌回归门禁（`robocollect verify-chaos --json`）：**6 / 6 全部通过**（`C1` 相机断连自愈、`C2` 慢盘有界背压、`C3` 写盘强杀原子恢复、`C4` 班前门禁硬拦截、`C5` 坏片注入供下游体检、`C6` 末集原子撤销）。

---

## 分层可选依赖

核心 CLI 仅依赖 `numpy`、`pyarrow`、`av`、`pillow`、`psutil`，不强绑重型可视化或物理引擎：

```bash
pip install robocollect-station                 # 纯核心 CLI + 合成双臂 + verify-chaos + bench
pip install "robocollect-station[web]"          # FastAPI + React/uPlot 边缘驾驶舱
pip install "robocollect-station[web,camera]"   # + 本机 USB/笔记本摄像头适配器
pip install "robocollect-station[web,sim]"      # + Gymnasium MuJoCo (Reacher-v5 / Pusher-v5) 物理仿真适配器
```

---

## 明确边界（没做什么）

- 不做产线后台与多租户系统：不含账号权限、员工白名单、班次排班或云端上传调度队列。
- 不替代离线清洗：只负责上游稳态落盘，离线只读体检、可逆修片与 LeRobot v3.0 导出由姊妹项目 [RoboData Workbench](https://github.com/MAHONGHAO1/Embodied-AI-Data-Processing-Platform) 承接。
- 合成与摄像头适配器不宣称具备硬件触发微秒同步，时间戳仅代表单调采集节拍。

## 开源协议

MIT
