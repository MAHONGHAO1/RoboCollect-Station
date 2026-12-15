import { Circle, RotateCcw, Square, Trash2 } from 'lucide-react';
import { pickText, type Lang } from './i18n';
import type { SessionState } from './types';

interface RecordingControlCardProps {
  lang: Lang;
  state: SessionState;
  taskPrompt: string;
  episodesCount: number;
  busy: boolean;
  onTaskPromptChange: (val: string) => void;
  onStart: () => void;
  onStop: () => void;
  onRecover: () => void;
  onDiscardLast: () => void;
}

export function RecordingControlCard({
  lang,
  state,
  taskPrompt,
  episodesCount,
  busy,
  onTaskPromptChange,
  onStart,
  onStop,
  onRecover,
  onDiscardLast,
}: RecordingControlCardProps) {
  const isRecording = state === 'RECORDING' || state === 'DEGRADED';
  const isArmed = state === 'ARMED';
  const isQuarantined = state === 'QUARANTINED';

  return (
    <div className="border-b px-3 py-2.5 space-y-2.5" style={{ borderColor: 'var(--border-subtle)' }}>
      <div className="space-y-1">
        <label
          htmlFor="task-prompt-input"
          className="text-[11px] font-medium block"
          style={{ color: 'var(--fg-secondary)' }}
        >
          {pickText(lang, '当前录制任务描述（LeRobot tasks.jsonl）', 'Task Prompt (LeRobot tasks.jsonl)')}
        </label>
        <input
          id="task-prompt-input"
          type="text"
          value={taskPrompt}
          disabled={isRecording}
          onChange={(e) => onTaskPromptChange(e.target.value)}
          className="w-full text-xs rounded border px-2 py-1 outline-none mono"
          style={{
            background: 'var(--bg-canvas)',
            borderColor: 'var(--border-strong)',
            color: 'var(--fg-primary)',
          }}
        />
      </div>

      <div className="flex items-center gap-1.5">
        {!isRecording && !isQuarantined && (
          <button
            type="button"
            data-testid="start-recording-btn"
            disabled={!isArmed || busy}
            onClick={onStart}
            className="flex-1 inline-flex items-center justify-center gap-1.5 text-xs font-semibold rounded px-3 py-1.5 cursor-pointer disabled:opacity-35"
            style={{ background: 'var(--accent)', color: 'var(--accent-ink)' }}
          >
            <Circle className="w-3 h-3 fill-current" />
            {pickText(lang, '开始独立进程录制', 'Start Isolated Recording')}
          </button>
        )}

        {isRecording && (
          <button
            type="button"
            data-testid="stop-recording-btn"
            disabled={busy}
            onClick={onStop}
            className="flex-1 inline-flex items-center justify-center gap-1.5 text-xs font-semibold rounded px-3 py-1.5 text-white cursor-pointer"
            style={{ background: 'var(--danger-strong)' }}
          >
            <Square className="w-3 h-3 fill-current" />
            {pickText(lang, '停止并原子提交', 'Stop & Atomic Commit')}
          </button>
        )}

        {isQuarantined && (
          <button
            type="button"
            data-testid="recover-quarantine-btn"
            disabled={busy}
            onClick={onRecover}
            className="flex-1 inline-flex items-center justify-center gap-1.5 text-xs font-semibold rounded px-3 py-1.5 text-black cursor-pointer"
            style={{ background: 'var(--warn)' }}
          >
            <RotateCcw className="w-3.5 h-3.5" />
            {pickText(lang, '隔离崩溃暂存并恢复', 'Quarantine Crash & Recover')}
          </button>
        )}

        <button
          type="button"
          data-testid="discard-last-btn"
          disabled={isRecording || episodesCount === 0 || busy}
          onClick={onDiscardLast}
          title={pickText(lang, 'C6: 原子撤销上一集', 'C6: Atomically discard last episode')}
          className="inline-flex items-center justify-center rounded border px-2 py-1.5 cursor-pointer disabled:opacity-35"
          style={{
            background: 'var(--bg-elevated)',
            borderColor: 'var(--border-strong)',
            color: 'var(--fg-secondary)',
          }}
        >
          <Trash2 className="w-3.5 h-3.5" />
        </button>
      </div>

      {!isArmed && !isRecording && !isQuarantined && (
        <p className="text-[11px]" style={{ color: 'var(--fg-muted)' }}>
          {pickText(
            lang,
            '门禁锁定：先点顶栏「运行班前体检」解锁录制。',
            'Gate locked: click "Run 6-Point Preflight" above to arm.',
          )}
        </p>
      )}
    </div>
  );
}
