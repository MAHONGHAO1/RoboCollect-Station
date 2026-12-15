import { pickText, type Lang } from './i18n';
import type { EpisodeRow, IncidentEntry, QuarantinedRun } from './types';

interface EpisodeLedgerCardProps {
  lang: Lang;
  episodes: EpisodeRow[];
  quarantinedRuns: QuarantinedRun[];
  incidents: IncidentEntry[];
}

export function EpisodeLedgerCard({
  lang,
  episodes,
  quarantinedRuns,
  incidents,
}: EpisodeLedgerCardProps) {
  return (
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
  );
}
