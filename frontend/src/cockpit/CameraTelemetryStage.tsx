import { Activity, ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Camera, Cpu } from 'lucide-react';
import { Group, Panel, Separator } from 'react-resizable-panels';
import { pickText, type Lang } from './i18n';
import { Viewport3D } from './sim3d/Viewport3D';
import { TelemetryChart } from './TelemetryChart';
import type {
  AdapterInfo,
  PreflightReport,
  Scene3DState,
  SessionState,
  StationCalibrationInfo,
  TeleopCommand,
  TelemetryPoint,
} from './types';

interface CameraTelemetryStageProps {
  lang: Lang;
  state: SessionState;
  adapter: AdapterInfo;
  preflight: PreflightReport | null;
  cameraStatus: Record<string, string>;
  frames: Record<string, string>;
  jointPreview: number[];
  scene3d?: Scene3DState;
  calibration?: StationCalibrationInfo | null;
  telemetry: TelemetryPoint;
  history: TelemetryPoint[];
  onNudgeControl: (dx: number, dy: number) => void;
  onTeleopCommand: (cmd: TeleopCommand) => void;
}

export function CameraTelemetryStage({
  lang, state, adapter, preflight, cameraStatus, frames, jointPreview,
  scene3d, calibration, telemetry, history, onNudgeControl, onTeleopCommand,
}: CameraTelemetryStageProps) {
  const ts = history.map((p) => p.ts_s);
  const fpsSeries = history.map((p) => p.actual_fps);
  const qSeries = history.map((p) => p.queue_depth);
  const rssSeries = history.map((p) => p.writer_rss_mb || p.parent_rss_mb);
  const latSeries = history.map((p) => p.step_latency_ms);
  const robotProfile = scene3d?.robot_profile || adapter.active_env || 'franka_panda';
  const camCount = adapter.cameras.length;

  return (
    <section className="h-full w-full flex flex-col overflow-hidden" style={{ background: 'var(--bg-canvas)' }}>
      {/* Explicit Preflight Failure Banner when blocked */}
      {preflight && !preflight.passed && (
        <div
          data-testid="preflight-failure-banner"
          className="px-3 py-1.5 border-b text-xs flex flex-wrap items-center gap-x-4 gap-y-1 shrink-0"
          style={{
            background: 'var(--danger-soft)',
            borderColor: 'var(--danger)',
            color: 'var(--danger)',
          }}
        >
          <span className="font-semibold">
            {pickText(lang, '班前体检未通过，录制门禁已锁定：', 'Preflight blocked — recording locked:')}
          </span>
          {preflight.checks
            .filter((c) => !c.passed)
            .map((c) => (
              <span key={c.check_id} className="mono text-[11px]">
                [{c.check_id}] {c.summary}
              </span>
            ))}
        </div>
      )}

      {/* Vertical Foxglove/Rerun Split: Top Visual Stage (3D + Multi-Cam) / Bottom Oscilloscope & Joints */}
      <Group orientation="vertical" className="flex-1 min-h-0">
        <Panel defaultSize="67%" minSize="38%">
          <Group orientation="horizontal" className="h-full w-full">
            {/* Left Primary Viewport: Three.js 3D Digital Twin + Draggable IK Gizmo */}
            <Panel defaultSize="54%" minSize="30%">
              <Viewport3D
                lang={lang}
                robotProfile={robotProfile}
                scene3d={scene3d}
                calibration={calibration}
                onTeleopCommand={onTeleopCommand}
              />
            </Panel>

            <Separator className="dock-separator-h" />

            {/* Right Multi-Camera Optics Grid */}
            <Panel defaultSize="46%" minSize="26%">
              <div
                className="h-full w-full flex flex-col overflow-hidden"
                style={{ background: 'var(--bg-viewport)' }}
              >
                <div
                  className="px-2.5 py-1 border-b flex items-center justify-between text-[11px] shrink-0"
                  style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
                >
                  <span className="mono font-medium flex items-center gap-1.5">
                    <Camera className="w-3.5 h-3.5" style={{ color: 'var(--accent)' }} />
                    {pickText(lang, `多路同步光学相机 (${camCount})`, `Multi-Camera Optics (${camCount})`)}
                  </span>
                  <span className="mono text-[10px]" style={{ color: 'var(--fg-muted)' }}>
                    pid={telemetry.writer_pid || 'idle'} · cap={telemetry.frames_captured} · drop={telemetry.frames_dropped}
                  </span>
                </div>

                <div
                  className={`flex-1 min-h-0 p-1.5 grid gap-1.5 overflow-hidden ${
                    camCount >= 3 ? 'grid-cols-2 grid-rows-2' : camCount === 2 ? 'grid-cols-1 grid-rows-2' : 'grid-cols-1'
                  }`}
                >
                  {adapter.cameras.map((cam, idx) => {
                    const status = cameraStatus[cam.key] || 'ok';
                    const isBad = status !== 'ok';
                    const rawFrame = frames[cam.key];
                    const src = rawFrame
                      ? rawFrame.startsWith('data:')
                        ? rawFrame
                        : `data:image/jpeg;base64,${rawFrame}`
                      : '';
                    const spanFull = camCount === 3 && idx === 0 ? 'col-span-2' : '';
                    return (
                      <div
                        key={cam.key}
                        className={`relative rounded border overflow-hidden flex items-center justify-center min-h-0 ${spanFull}`}
                        style={{
                          background: '#05070a',
                          borderColor: isBad ? 'var(--danger)' : 'var(--border-subtle)',
                        }}
                      >
                        {src ? (
                          <img src={src} alt={cam.key} className="w-full h-full object-contain" />
                        ) : (
                          <span className="mono text-[11px] text-slate-500">
                            {pickText(lang, '等待相机帧...', 'Awaiting stream...')}
                          </span>
                        )}
                        <div className="absolute top-1.5 left-1.5 right-1.5 flex items-center justify-between pointer-events-none">
                          <span
                            className="mono text-[10px] px-1.5 py-0.5 rounded"
                            style={{ background: 'rgba(11,13,16,0.8)', color: '#e6eaf0' }}
                          >
                            {cam.key.replace('observation.images.', '')}
                          </span>
                          <span
                            className="mono text-[10px] px-1.5 py-0.5 rounded"
                            style={{
                              background: isBad ? 'var(--danger)' : 'rgba(11,13,16,0.8)',
                              color: isBad ? '#fff' : '#10b981',
                            }}
                          >
                            {isBad ? 'DROPPED' : `${cam.width}×${cam.height} · ${cam.fps}Hz`}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </Panel>
          </Group>
        </Panel>

        <Separator className="dock-separator-v" />

        {/* Bottom Dock: 4-Channel uPlot Oscilloscope + Named Joint Gauges + Nudge Pad */}
        <Panel defaultSize="33%" minSize="22%">
          <div className="h-full w-full flex flex-col overflow-hidden" style={{ background: 'var(--bg-panel)' }}>
            <div className="grid grid-cols-2 lg:grid-cols-4 border-b shrink-0" style={{ borderColor: 'var(--border-subtle)' }}>
              <TelemetryChart
                title={pickText(lang, '采集帧率', 'Capture FPS')}
                unit="Hz"
                color="#38bdf8"
                timestamps={ts}
                values={fpsSeries}
                latestValue={telemetry.actual_fps}
                subtitle={`target=${telemetry.target_fps}Hz · ${state}`}
              />
              <TelemetryChart
                title={pickText(lang, '有界写盘队列', 'IPC Queue')}
                unit={`/${telemetry.queue_capacity}`}
                color="#f59e0b"
                timestamps={ts}
                values={qSeries}
                latestValue={telemetry.queue_depth}
                subtitle={`peak=${telemetry.max_queue_depth} · drop=${telemetry.frames_dropped}`}
              />
              <TelemetryChart
                title={pickText(lang, '写盘进程内存', 'Writer RSS')}
                unit="MB"
                color="#10b981"
                timestamps={ts}
                values={rssSeries}
                latestValue={telemetry.writer_rss_mb || telemetry.parent_rss_mb}
                subtitle={`parent=${telemetry.parent_rss_mb.toFixed(1)}MB · cpu=${telemetry.writer_cpu_pct}%`}
              />
              <TelemetryChart
                title={pickText(lang, '单步采集延迟', 'Step Latency')}
                unit="ms"
                color="#f43f5e"
                timestamps={ts}
                values={latSeries}
                latestValue={telemetry.step_latency_ms}
                subtitle={`budget=${(1000 / Math.max(1, telemetry.target_fps)).toFixed(1)}ms`}
              />
            </div>

            {/* Named Joint Telemetry Strip + Interactive Nudge Pad */}
            <div className="flex-1 min-h-0 px-3 py-1.5 flex items-center justify-between gap-3 overflow-y-auto">
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-1.5 text-[11px] font-medium mb-1" style={{ color: 'var(--fg-secondary)' }}>
                  <Activity className="w-3 h-3" style={{ color: 'var(--accent)' }} />
                  {pickText(lang, `关节实时遥测 (${adapter.state_dim}-DOF · rad)`, `Joint Telemetry (${adapter.state_dim}-DOF · rad)`)}
                </div>
                <div className="grid grid-cols-4 sm:grid-cols-7 gap-1">
                  {adapter.joint_names.slice(0, 14).map((name, idx) => {
                    const val = jointPreview[idx] ?? 0;
                    const pct = Math.max(4, Math.min(96, 50 + val * 15));
                    return (
                      <div
                        key={name}
                        className="rounded border px-1.5 py-0.5"
                        style={{ background: 'var(--bg-canvas)', borderColor: 'var(--border-subtle)' }}
                      >
                        <div className="flex items-center justify-between gap-1 text-[9px] mono">
                          <span className="truncate" style={{ color: 'var(--fg-muted)' }}>
                            {name.replace('panda_', 'j_').replace('left_', 'L_').replace('right_', 'R_')}
                          </span>
                          <span className="font-semibold" style={{ color: 'var(--fg-primary)' }}>
                            {val.toFixed(2)}
                          </span>
                        </div>
                        <div className="h-1 mt-0.5 rounded-sm overflow-hidden" style={{ background: 'var(--bg-muted)' }}>
                          <div className="h-full" style={{ width: `${pct}%`, background: 'var(--accent)' }} />
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              <div className="flex items-center gap-1.5 shrink-0 pl-2 border-l" style={{ borderColor: 'var(--border-subtle)' }}>
                <div className="flex flex-col items-center gap-0.5">
                  <span className="text-[9px] mono flex items-center gap-1" style={{ color: 'var(--fg-muted)' }}>
                    <Cpu className="w-2.5 h-2.5" />
                    XY
                  </span>
                  <button
                    type="button"
                    aria-label="Nudge Up"
                    onClick={() => onNudgeControl(0, 1)}
                    className="p-1 rounded border cursor-pointer"
                    style={{ background: 'var(--bg-elevated)', borderColor: 'var(--border-strong)' }}
                  >
                    <ArrowUp className="w-3 h-3" />
                  </button>
                  <div className="flex items-center gap-0.5">
                    <button
                      type="button"
                      aria-label="Nudge Left"
                      onClick={() => onNudgeControl(-1, 0)}
                      className="p-1 rounded border cursor-pointer"
                      style={{ background: 'var(--bg-elevated)', borderColor: 'var(--border-strong)' }}
                    >
                      <ArrowLeft className="w-3 h-3" />
                    </button>
                    <button
                      type="button"
                      aria-label="Nudge Down"
                      onClick={() => onNudgeControl(0, -1)}
                      className="p-1 rounded border cursor-pointer"
                      style={{ background: 'var(--bg-elevated)', borderColor: 'var(--border-strong)' }}
                    >
                      <ArrowDown className="w-3 h-3" />
                    </button>
                    <button
                      type="button"
                      aria-label="Nudge Right"
                      onClick={() => onNudgeControl(1, 0)}
                      className="p-1 rounded border cursor-pointer"
                      style={{ background: 'var(--bg-elevated)', borderColor: 'var(--border-strong)' }}
                    >
                      <ArrowRight className="w-3 h-3" />
                    </button>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </Panel>
      </Group>
    </section>
  );
}
