import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  Flame,
  Play,
  RotateCcw,
  Skull,
  Square,
  Trash2,
} from 'lucide-react';
import { pickText, type Lang } from './i18n';
import type {
  ChaosConfig,
  EpisodeRow,
  IncidentEntry,
  QuarantinedRun,
  RoboDataHandoffResult,
  SessionState,
} from './types';

interface ControlChaosPanelProps {
  lang: Lang;
  state: SessionState;
  taskPrompt: string;
  outputDir: string;
  chaos: ChaosConfig;
  episodes: EpisodeRow[];
  quarantinedRuns: QuarantinedRun[];
  incidents: IncidentEntry[];
  handoff: RoboDataHandoffResult | null;
  busy: boolean;
  onTaskPromptChange: (val: string) => void;
  onStart: () => void;
  onStop: () => void;
  onRecover: () => void;
  onDiscardLast: () => void;
  onUpdateChaos: (patch: Partial<ChaosConfig>) => void;
  onKillWriter: () => void;
  onCheckRoboData: () => void;
}

export function ControlChaosPanel({
  lang,
  state,
  taskPrompt,
  outputDir,
  chaos,
  episodes,
  quarantinedRuns,
  incidents,
  handoff,
  busy,
  onTaskPromptChange,
  onStart,
  onStop,
  onRecover,
  onDiscardLast,
  onUpdateChaos,
  onKillWriter,
  onCheckRoboData,
}: ControlChaosPanelProps) {
  const isRecording = state === 'RECORDING' || state === 'DEGRADED';
  const isArmed = state === 'ARMED';
  const isQuarantined = state === 'QUARANTINED';

  return (
    <aside className="w-full lg:w-[360px] shrink-0 flex flex-col gap-3 overflow-y-auto pl-0.5">
      {/* Primary Capture Controls */}
      <div
        className="rounded-xl border p-3.5 space-y-3"
        style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
      >
        <div className="space-y-1">
          <label
            htmlFor="task-prompt-input"
            className="text-xs font-medium block"
            style={{ color: 'var(--fg-secondary)' }}
          >
            {pickText(lang, '当前录制任务描述（写入 LeRobot tasks.jsonl）', 'Task Prompt (LeRobot tasks.jsonl)')}
          </label>
          <input
            id="task-prompt-input"
            type="text"
            value={taskPrompt}
            disabled={isRecording}
            onChange={(e) => onTaskPromptChange(e.target.value)}
            className="w-full text-xs rounded-lg border px-2.5 py-1.5 outline-none mono"
            style={{
              background: 'var(--bg-canvas)',
              borderColor: 'var(--border-strong)',
              color: 'var(--fg-primary)',
            }}
          />
        </div>

        <div className="flex items-center gap-2">
          {!isRecording && !isQuarantined && (
            <button
              type="button"
              data-testid="start-recording-btn"
              disabled={!isArmed || busy}
              onClick={onStart}
              className="flex-1 inline-flex items-center justify-center gap-1.5 text-xs font-semibold rounded-lg px-3 py-2 text-white cursor-pointer disabled:opacity-40"
              style={{ background: 'var(--accent)' }}
            >
              <Play className="w-3.5 h-3.5" />
              {pickText(lang, '开始独立进程录制', 'Start Isolated Recording')}
            </button>
          )}

          {isRecording && (
            <button
              type="button"
              data-testid="stop-recording-btn"
              disabled={busy}
              onClick={onStop}
              className="flex-1 inline-flex items-center justify-center gap-1.5 text-xs font-semibold rounded-lg px-3 py-2 text-white cursor-pointer"
              style={{ background: 'var(--danger)' }}
            >
              <Square className="w-3.5 h-3.5" />
              {pickText(lang, '停止并原子提交', 'Stop & Atomic Commit')}
            </button>
          )}

          {isQuarantined && (
            <button
              type="button"
              data-testid="recover-quarantine-btn"
              disabled={busy}
              onClick={onRecover}
              className="flex-1 inline-flex items-center justify-center gap-1.5 text-xs font-semibold rounded-lg px-3 py-2 text-white cursor-pointer"
              style={{ background: 'var(--warn)' }}
            >
              <RotateCcw className="w-3.5 h-3.5" />
              {pickText(lang, '隔离崩溃暂存并恢复', 'Quarantine Crash & Recover')}
            </button>
          )}

          <button
            type="button"
            data-testid="discard-last-btn"
            disabled={isRecording || episodes.length === 0 || busy}
            onClick={onDiscardLast}
            title={pickText(lang, 'C6: 原子撤销上一集', 'C6: Atomically discard last episode')}
            className="inline-flex items-center justify-center rounded-lg border px-2.5 py-2 cursor-pointer disabled:opacity-40"
            style={{ borderColor: 'var(--border-strong)', color: 'var(--fg-secondary)' }}
          >
            <Trash2 className="w-3.5 h-3.5" />
          </button>
        </div>

        {!isArmed && !isRecording && !isQuarantined && (
          <p className="text-[11px]" style={{ color: 'var(--fg-muted)' }}>
            {pickText(
              lang,
              '门禁保护中：请先点击顶栏「运行班前体检」解锁录制。',
              'Gate locked: click "Run 6-Point Preflight" above to arm recording.',
            )}
          </p>
        )}
      </div>

      {/* Chaos Fault Injection Sandbox (C1-C5) */}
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

      {/* RoboData Workbench Direct Handoff */}
      <div
        className="rounded-xl border p-3.5 space-y-2.5"
        style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
      >
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold flex items-center gap-1.5">
            <ExternalLink className="w-3.5 h-3.5" style={{ color: 'var(--accent)' }} />
            {pickText(lang, '下游 RoboData 体检交接', 'RoboData Workbench Handoff')}
          </span>
          <button
            type="button"
            data-testid="robodata-check-btn"
            disabled={episodes.length === 0 || isRecording || busy}
            onClick={onCheckRoboData}
            className="text-xs font-medium px-2.5 py-1 rounded-lg cursor-pointer disabled:opacity-40"
            style={{ background: 'var(--accent-soft)', color: 'var(--accent)' }}
          >
            {pickText(lang, '一键运行体检', 'Run RoboData Check')}
          </button>
        </div>

        <div className="mono text-[11px] truncate" style={{ color: 'var(--fg-muted)' }} title={outputDir}>
          {outputDir}
        </div>

        {handoff && (
          <div
            data-testid="robodata-handoff-result"
            className="rounded-lg border p-2.5 text-xs space-y-1.5"
            style={{
              background: handoff.passed ? 'var(--ok-soft)' : 'var(--warn-soft)',
              borderColor: handoff.passed ? 'var(--ok)' : 'var(--warn)',
            }}
          >
            <div
              className="font-semibold flex items-center gap-1.5"
              style={{ color: handoff.passed ? 'var(--ok)' : 'var(--warn)' }}
            >
              {handoff.passed ? <CheckCircle2 className="w-3.5 h-3.5" /> : <AlertTriangle className="w-3.5 h-3.5" />}
              {handoff.checked
                ? handoff.passed
                  ? pickText(
                      lang,
                      `RoboData 体检全绿 (${handoff.episodes_checked} 集, 0 问题)`,
                      `RoboData Passed (${handoff.episodes_checked} ep, 0 issues)`,
                    )
                  : pickText(
                      lang,
                      `RoboData 检出 ${handoff.issues_count} 项异常`,
                      `RoboData Flagged ${handoff.issues_count} issue(s)`,
                    )
                : pickText(lang, '本机未安装 robodata CLI，可复制下方命令', 'robodata CLI not in PATH')}
            </div>
            {handoff.issues_preview && handoff.issues_preview.length > 0 && (
              <div className="mono text-[11px] space-y-0.5">
                {handoff.issues_preview.slice(0, 4).map((it, i) => (
                  <div key={i}>
                    • ep#{it.episode_index}: [{it.rule}] {it.message}
                  </div>
                ))}
              </div>
            )}
            <code
              className="mono text-[10px] block rounded px-2 py-1 break-all"
              style={{ background: 'var(--bg-canvas)', color: 'var(--fg-secondary)' }}
            >
              {handoff.open_command}
            </code>
          </div>
        )}
      </div>

      {/* Committed Episode Ledger + Crash Audit */}
      <div
        className="rounded-xl border p-3.5 space-y-2 flex-1 min-h-[140px]"
        style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
      >
        <div className="flex items-center justify-between text-xs font-semibold">
          <span>
            {pickText(lang, `已提交 LeRobot 剧集 (${episodes.length})`, `Committed Episodes (${episodes.length})`)}
          </span>
          {quarantinedRuns.length > 0 && (
            <span
              className="mono text-[10px] px-1.5 py-0.5 rounded"
              style={{ background: 'var(--warn-soft)', color: 'var(--warn)' }}
            >
              {quarantinedRuns.length} {pickText(lang, '隔离崩溃', 'quarantined')}
            </span>
          )}
        </div>

        {episodes.length === 0 ? (
          <p className="text-xs" style={{ color: 'var(--fg-muted)' }}>
            {pickText(lang, '尚无已提交剧集。通过体检后即可开始录制。', 'No committed episodes yet.')}
          </p>
        ) : (
          <div className="space-y-1.5 max-h-[160px] overflow-y-auto">
            {episodes.map((ep) => (
              <div
                key={ep.episode_index}
                data-testid={`episode-row-${ep.episode_index}`}
                className="rounded-lg border px-2.5 py-1.5 flex items-center justify-between text-xs"
                style={{ background: 'var(--bg-canvas)', borderColor: 'var(--border-subtle)' }}
              >
                <div className="min-w-0">
                  <div className="mono font-semibold">
                    episode_{String(ep.episode_index).padStart(6, '0')}
                  </div>
                  <div className="text-[11px] truncate" style={{ color: 'var(--fg-muted)' }}>
                    {ep.tasks[0] || 'default'}
                  </div>
                </div>
                <div className="mono text-[11px] text-right shrink-0" style={{ color: 'var(--fg-secondary)' }}>
                  <div>{ep.length} frames</div>
                  <div>{ep.size_kb} KB</div>
                </div>
              </div>
            ))}
          </div>
        )}

        {incidents.length > 0 && (
          <div className="pt-2 border-t space-y-1" style={{ borderColor: 'var(--border-subtle)' }}>
            <div className="text-[11px] font-medium" style={{ color: 'var(--fg-muted)' }}>
              {pickText(lang, '最近事件日志', 'Recent Edge Audit Events')}
            </div>
            <div className="space-y-0.5 max-h-[84px] overflow-y-auto mono text-[10px]">
              {incidents
                .slice(-5)
                .reverse()
                .map((inc, idx) => (
                  <div key={idx} className="truncate" style={{ color: 'var(--fg-secondary)' }}>
                    [{inc.kind}] {inc.message}
                  </div>
                ))}
            </div>
          </div>
        )}
      </div>
    </aside>
  );
}
