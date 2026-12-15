import { AlertTriangle, CheckCircle2, ExternalLink } from 'lucide-react';
import { pickText, type Lang } from './i18n';
import type { RoboDataHandoffResult, SessionState } from './types';

interface RoboDataHandoffCardProps {
  lang: Lang;
  state: SessionState;
  outputDir: string;
  episodesCount: number;
  handoff: RoboDataHandoffResult | null;
  busy: boolean;
  onCheckRoboData: () => void;
}

export function RoboDataHandoffCard({
  lang,
  state,
  outputDir,
  episodesCount,
  handoff,
  busy,
  onCheckRoboData,
}: RoboDataHandoffCardProps) {
  const isRecording = state === 'RECORDING' || state === 'DEGRADED';

  return (
    <div className="border-b px-3 py-2.5 space-y-2" style={{ borderColor: 'var(--border-subtle)' }}>
      <div className="flex items-center justify-between gap-2">
        <span className="text-[11px] font-semibold flex items-center gap-1.5">
          <ExternalLink className="w-3.5 h-3.5" style={{ color: 'var(--accent)' }} />
          {pickText(lang, '下游 RoboData 体检交接', 'RoboData QC Handoff')}
        </span>
        <button
          type="button"
          data-testid="robodata-check-btn"
          disabled={episodesCount === 0 || isRecording || busy}
          onClick={onCheckRoboData}
          className="text-[11px] font-medium px-2 py-0.5 rounded border cursor-pointer disabled:opacity-35"
          style={{
            background: 'var(--accent-soft)',
            borderColor: 'var(--accent)',
            color: 'var(--accent)',
          }}
        >
          {pickText(lang, '运行体检', 'Run QC')}
        </button>
      </div>

      <div className="mono text-[10px] truncate" style={{ color: 'var(--fg-muted)' }} title={outputDir}>
        {outputDir}
      </div>

      {handoff && (
        <div
          data-testid="robodata-handoff-result"
          className="rounded border p-2 text-[11px] space-y-1.5"
          style={{
            background: handoff.passed ? 'var(--ok-soft)' : 'var(--warn-soft)',
            borderColor: handoff.passed ? 'var(--ok)' : 'var(--warn)',
          }}
        >
          <div
            className="font-semibold flex items-center gap-1.5"
            style={{ color: handoff.passed ? 'var(--ok)' : 'var(--warn)' }}
          >
            {handoff.passed ? (
              <CheckCircle2 className="w-3.5 h-3.5" />
            ) : (
              <AlertTriangle className="w-3.5 h-3.5" />
            )}
            {handoff.checked
              ? handoff.passed
                ? pickText(
                    lang,
                    `RoboData 全绿 (${handoff.episodes_checked} 集, 0 问题)`,
                    `RoboData Passed (${handoff.episodes_checked} ep, 0 issues)`,
                  )
                : pickText(
                    lang,
                    `RoboData 检出 ${handoff.issues_count} 项异常`,
                    `RoboData Flagged ${handoff.issues_count} issue(s)`,
                  )
              : pickText(lang, '本机未安装 robodata CLI', 'robodata CLI not in PATH')}
          </div>
          {handoff.issues_preview && handoff.issues_preview.length > 0 && (
            <div className="mono text-[10px] space-y-0.5">
              {handoff.issues_preview.slice(0, 4).map((it, i) => (
                <div key={i}>
                  • ep#{it.episode_index}: [{it.rule}] {it.message}
                </div>
              ))}
            </div>
          )}
          <code
            className="mono text-[10px] block rounded px-1.5 py-1 break-all border"
            style={{
              background: 'var(--bg-canvas)',
              borderColor: 'var(--border-subtle)',
              color: 'var(--fg-secondary)',
            }}
          >
            {handoff.open_command}
          </code>
        </div>
      )}
    </div>
  );
}
