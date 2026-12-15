import { Flame, Skull } from 'lucide-react';
import { pickText, type Lang } from './i18n';
import type { ChaosConfig, SessionState } from './types';

interface ChaosSandboxCardProps {
  lang: Lang;
  state: SessionState;
  chaos: ChaosConfig;
  busy: boolean;
  onUpdateChaos: (patch: Partial<ChaosConfig>) => void;
  onKillWriter: () => void;
}

export function ChaosSandboxCard({
  lang,
  state,
  chaos,
  busy,
  onUpdateChaos,
  onKillWriter,
}: ChaosSandboxCardProps) {
  const isRecording = state === 'RECORDING' || state === 'DEGRADED';

  return (
    <div
      className="rounded-xl border p-3.5 space-y-2.5"
      style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
    >
      <div className="flex items-center justify-between">
        <span className="text-xs font-semibold flex items-center gap-1.5">
          <Flame className="w-3.5 h-3.5" style={{ color: 'var(--warn)' }} />
          {pickText(lang, '一键混沌故障注入台', 'Chaos Fault Injection Sandbox')}
        </span>
        <span className="mono text-[10px]" style={{ color: 'var(--fg-muted)' }}>
          C1–C5
        </span>
      </div>

      <label className="flex items-center justify-between text-xs gap-2 cursor-pointer">
        <span>{pickText(lang, 'C1 相机短暂断连 (1.5s)', 'C1 Camera Dropout (1.5s)')}</span>
        <input
          type="checkbox"
          data-testid="chaos-c1-toggle"
          checked={chaos.c1_camera_drop_s > 0}
          onChange={(e) => onUpdateChaos({ c1_camera_drop_s: e.target.checked ? 1.5 : 0 })}
        />
      </label>

      <label className="flex items-center justify-between text-xs gap-2 cursor-pointer">
        <span>{pickText(lang, 'C2 慢盘 IO 背压 (80ms/帧)', 'C2 Slow Disk Backpressure (80ms)')}</span>
        <input
          type="checkbox"
          data-testid="chaos-c2-toggle"
          checked={chaos.c2_slow_disk_ms > 0}
          onChange={(e) => onUpdateChaos({ c2_slow_disk_ms: e.target.checked ? 80 : 0 })}
        />
      </label>

      <label className="flex items-center justify-between text-xs gap-2 cursor-pointer">
        <span>{pickText(lang, 'C4 模拟磁盘空间不足拦体检', 'C4 Block Preflight (Low Disk)')}</span>
        <input
          type="checkbox"
          data-testid="chaos-c4-toggle"
          checked={chaos.c4_preflight_disk_low}
          onChange={(e) => onUpdateChaos({ c4_preflight_disk_low: e.target.checked })}
        />
      </label>

      <label className="flex items-center justify-between text-xs gap-2 cursor-pointer">
        <span>{pickText(lang, 'C5 注入时钟跳变与毛刺 (供下游体检)', 'C5 Inject Timestamp + Joint Spike')}</span>
        <input
          type="checkbox"
          data-testid="chaos-c5-toggle"
          checked={chaos.c5_timestamp_spike}
          onChange={(e) => onUpdateChaos({ c5_timestamp_spike: e.target.checked })}
        />
      </label>

      <button
        type="button"
        data-testid="chaos-c3-kill-btn"
        disabled={!isRecording || busy}
        onClick={onKillWriter}
        className="w-full inline-flex items-center justify-center gap-1.5 text-xs font-medium rounded-lg border px-2.5 py-1.5 cursor-pointer disabled:opacity-40"
        style={{
          background: 'var(--danger-soft)',
          borderColor: 'var(--danger)',
          color: 'var(--danger)',
        }}
      >
        <Skull className="w-3.5 h-3.5" />
        {pickText(lang, 'C3 立刻强杀写盘子进程 (SIGKILL)', 'C3 Hard-Kill Writer Subprocess')}
      </button>
    </div>
  );
}
