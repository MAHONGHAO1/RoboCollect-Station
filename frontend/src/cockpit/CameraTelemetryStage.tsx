import { Activity, ArrowDown, ArrowLeft, ArrowRight, ArrowUp, Camera, Cpu } from 'lucide-react';
import { pickText, type Lang } from './i18n';
import { TelemetryChart } from './TelemetryChart';
import type { AdapterInfo, PreflightReport, SessionState, TelemetryPoint } from './types';

interface CameraTelemetryStageProps {
  lang: Lang;
  state: SessionState;
  adapter: AdapterInfo;
  preflight: PreflightReport | null;
  cameraStatus: Record<string, string>;
  frames: Record<string, string>;
  jointPreview: number[];
  telemetry: TelemetryPoint;
  history: TelemetryPoint[];
  episodesCount: number;
  hasChaosTriggered: boolean;
  onNudgeControl: (dx: number, dy: number) => void;
}

export function CameraTelemetryStage({
  lang,
  state,
  adapter,
  preflight,
  cameraStatus,
  frames,
  jointPreview,
  telemetry,
  history,
  episodesCount,
  hasChaosTriggered,
  onNudgeControl,
}: CameraTelemetryStageProps) {
  const ts = history.map((p) => p.ts_s);
  const fpsSeries = history.map((p) => p.actual_fps);
  const qSeries = history.map((p) => p.queue_depth);
  const rssSeries = history.map((p) => p.writer_rss_mb || p.parent_rss_mb);
  const latSeries = history.map((p) => p.step_latency_ms);

  const steps = [
    {
      num: '1',
      done: Boolean(preflight?.passed),
      label: pickText(lang, '通过 6 项班前体检', 'Pass 6-Point Preflight'),
    },
    {
      num: '2',
      done: episodesCount > 0,
      label: pickText(lang, '录制标准 LeRobot v2.1 剧集', 'Record Clean LeRobot v2.1'),
    },
    {
      num: '3',
      done: hasChaosTriggered,
      label: pickText(lang, '拨动故障注入看降级与恢复', 'Inject Edge Chaos & Recover'),
    },
    {
      num: '4',
      done: episodesCount > 0,
      label: pickText(lang, '一键送入 RoboData 体检', 'Verify in RoboData'),
    },
  ];

  return (
    <section className="flex-1 min-w-0 flex flex-col gap-3 overflow-y-auto pr-1">
      {/* 3-Minute Guided Showcase Stepper */}
      <div
        className="rounded-xl border px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-2"
        style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
      >
        <div className="flex flex-wrap items-center gap-3">
          {steps.map((s) => (
            <div key={s.num} className="flex items-center gap-1.5 text-xs">
              <span
                className="mono inline-flex h-5 w-5 items-center justify-center rounded-full text-[11px] font-semibold"
                style={{
                  background: s.done ? 'var(--ok-soft)' : 'var(--bg-muted)',
                  color: s.done ? 'var(--ok)' : 'var(--fg-secondary)',
                }}
              >
                {s.num}
              </span>
              <span style={{ color: s.done ? 'var(--fg-primary)' : 'var(--fg-secondary)' }}>
                {s.label}
              </span>
            </div>
          ))}
        </div>
        <span className="mono text-[11px]" style={{ color: 'var(--fg-muted)' }}>
          writer pid={telemetry.writer_pid || 'idle'} · captured={telemetry.frames_captured} ·
          written={telemetry.frames_written} · dropped={telemetry.frames_dropped}
        </span>
      </div>

      {/* Explicit Preflight Failure Panel when blocked */}
      {preflight && !preflight.passed && (
        <div
          data-testid="preflight-failure-banner"
          className="rounded-xl border p-3 text-xs space-y-1.5"
          style={{
            background: 'var(--danger-soft)',
            borderColor: 'var(--danger)',
            color: 'var(--danger)',
          }}
        >
          <div className="font-semibold">
            {pickText(lang, '班前体检未通过，录制门禁已锁定：', 'Preflight blocked — recording locked:')}
          </div>
          {preflight.checks
            .filter((c) => !c.passed)
            .map((c) => (
              <div key={c.check_id} className="mono">
                • [{c.check_id}] {c.summary} {c.remediation ? `— ${c.remediation}` : ''}
              </div>
            ))}
        </div>
      )}

      {/* Multi-Camera Live Preview Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {adapter.cameras.map((cam) => {
          const status = cameraStatus[cam.key] || 'ok';
          const isBad = status !== 'ok';
          const rawFrame = frames[cam.key];
          const src = rawFrame
            ? rawFrame.startsWith('data:')
              ? rawFrame
              : `data:image/jpeg;base64,${rawFrame}`
            : '';
          return (
            <div
              key={cam.key}
              className="rounded-xl border overflow-hidden flex flex-col"
              style={{
                background: 'var(--bg-panel)',
                borderColor: isBad ? 'var(--danger)' : 'var(--border-subtle)',
              }}
            >
              <div
                className="px-3 py-1.5 border-b flex items-center justify-between text-xs"
                style={{ borderColor: 'var(--border-subtle)' }}
              >
                <span className="mono font-medium flex items-center gap-1.5 truncate">
                  <Camera className="w-3.5 h-3.5" style={{ color: 'var(--accent)' }} />
                  {cam.key.replace('observation.images.', '')}
                </span>
                <span
                  className="mono text-[11px] px-1.5 py-0.5 rounded"
                  style={{
                    background: isBad ? 'var(--danger-soft)' : 'var(--ok-soft)',
                    color: isBad ? 'var(--danger)' : 'var(--ok)',
                  }}
                >
                  {isBad ? 'DROPPED' : `${cam.width}x${cam.height} @ ${cam.fps}Hz`}
                </span>
              </div>
              <div className="aspect-[4/3] bg-slate-950 flex items-center justify-center relative">
                {src ? (
                  <img
                    src={src}
                    alt={cam.key}
                    className="w-full h-full object-contain"
                  />
                ) : (
                  <span className="mono text-xs text-slate-400">
                    {pickText(lang, '等待实时预览帧...', 'Awaiting live preview frame...')}
                  </span>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {/* Real-Time uPlot Steady-State Telemetry Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
        <TelemetryChart
          title={pickText(lang, '采集帧率', 'Capture FPS')}
          unit="Hz"
          color="#4338ca"
          timestamps={ts}
          values={fpsSeries}
          latestValue={telemetry.actual_fps}
          subtitle={`target=${telemetry.target_fps} Hz · state=${state}`}
        />
        <TelemetryChart
          title={pickText(lang, '有界写盘队列', 'Bounded IPC Queue')}
          unit={`/${telemetry.queue_capacity}`}
          color="#b45309"
          timestamps={ts}
          values={qSeries}
          latestValue={telemetry.queue_depth}
          subtitle={`peak=${telemetry.max_queue_depth} · dropped=${telemetry.frames_dropped}`}
        />
        <TelemetryChart
          title={pickText(lang, '写盘子进程内存', 'Writer Subprocess RSS')}
          unit="MB"
          color="#15803d"
          timestamps={ts}
          values={rssSeries}
          latestValue={telemetry.writer_rss_mb || telemetry.parent_rss_mb}
          subtitle={`parent=${telemetry.parent_rss_mb.toFixed(1)} MB · cpu=${telemetry.writer_cpu_pct}%`}
        />
        <TelemetryChart
          title={pickText(lang, '单步采集延迟', 'Step Latency')}
          unit="ms"
          color="#be123c"
          timestamps={ts}
          values={latSeries}
          latestValue={telemetry.step_latency_ms}
          subtitle={`budget=${(1000 / Math.max(1, telemetry.target_fps)).toFixed(1)} ms`}
        />
      </div>

      {/* Joint Vector Monitor + Interactive Teleop Nudge Pad */}
      <div
        className="rounded-xl border p-3 flex flex-wrap items-center justify-between gap-3"
        style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
      >
        <div className="flex-1 min-w-[240px]">
          <div className="flex items-center gap-1.5 text-xs font-medium mb-2">
            <Activity className="w-3.5 h-3.5" style={{ color: 'var(--accent)' }} />
            {pickText(lang, `实时关节状态 (${adapter.state_dim}-DOF)`, `Live Joint State (${adapter.state_dim}-DOF)`)}
          </div>
          <div className="grid grid-cols-4 sm:grid-cols-6 gap-1.5">
            {adapter.joint_names.slice(0, 12).map((name, idx) => {
              const val = jointPreview[idx] ?? 0;
              return (
                <div
                  key={name}
                  className="rounded border px-2 py-1"
                  style={{ background: 'var(--bg-canvas)', borderColor: 'var(--border-subtle)' }}
                >
                  <div className="text-[10px] truncate" style={{ color: 'var(--fg-muted)' }}>
                    {name.replace('left_', 'L_').replace('right_', 'R_')}
                  </div>
                  <div className="mono text-xs font-semibold">{val.toFixed(2)}</div>
                </div>
              );
            })}
          </div>
        </div>

        <div className="flex flex-col items-center gap-1 shrink-0">
          <span className="text-[11px] flex items-center gap-1" style={{ color: 'var(--fg-muted)' }}>
            <Cpu className="w-3 h-3" />
            {pickText(lang, '交互微调控制', 'Interactive Nudge')}
          </span>
          <button
            type="button"
            aria-label="Nudge Up"
            onClick={() => onNudgeControl(0, 1)}
            className="p-1.5 rounded border cursor-pointer"
            style={{ borderColor: 'var(--border-strong)' }}
          >
            <ArrowUp className="w-3.5 h-3.5" />
          </button>
          <div className="flex items-center gap-1">
            <button
              type="button"
              aria-label="Nudge Left"
              onClick={() => onNudgeControl(-1, 0)}
              className="p-1.5 rounded border cursor-pointer"
              style={{ borderColor: 'var(--border-strong)' }}
            >
              <ArrowLeft className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              aria-label="Nudge Down"
              onClick={() => onNudgeControl(0, -1)}
              className="p-1.5 rounded border cursor-pointer"
              style={{ borderColor: 'var(--border-strong)' }}
            >
              <ArrowDown className="w-3.5 h-3.5" />
            </button>
            <button
              type="button"
              aria-label="Nudge Right"
              onClick={() => onNudgeControl(1, 0)}
              className="p-1.5 rounded border cursor-pointer"
              style={{ borderColor: 'var(--border-strong)' }}
            >
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
