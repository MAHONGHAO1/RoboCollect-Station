import { AlertTriangle, CheckCircle2, Clock, RotateCcw, ShieldAlert, ShieldCheck } from 'lucide-react';
import { useState } from 'react';
import { pickText, type Lang } from '../cockpit/i18n';
import type { EpisodeQCReport } from './types';

interface TrafficLightHeroProps {
  lang: Lang;
  report: EpisodeQCReport | null;
  reviewPending: boolean;
  busy: boolean;
  watcherStatus?: string;
  onDiscardPending?: () => void;
  onApprovePending?: (reason?: string) => void;
}

const LIGHT_STYLES = {
  green: {
    border: '#10b981',
    bg: 'rgba(16, 185, 129, 0.12)',
    badgeBg: '#059669',
    text: '#059669',
    labelZh: '绿灯通过',
    labelEn: 'GREEN PASS',
  },
  yellow: {
    border: '#f59e0b',
    bg: 'rgba(245, 158, 11, 0.12)',
    badgeBg: '#d97706',
    text: '#d97706',
    labelZh: '黄灯提醒',
    labelEn: 'YELLOW WARN',
  },
  red: {
    border: '#ef4444',
    bg: 'rgba(239, 68, 68, 0.14)',
    badgeBg: '#dc2626',
    text: '#dc2626',
    labelZh: '红灯拦截',
    labelEn: 'RED BLOCK',
  },
} as const;

export function TrafficLightHero({
  lang,
  report,
  reviewPending,
  busy,
  watcherStatus,
  onDiscardPending,
  onApprovePending,
}: TrafficLightHeroProps) {
  const [overrideReason, setOverrideReason] = useState('');
  if (!report) {
    return (
      <section
        data-testid="traffic-light-hero"
        className="rounded-xl border px-5 py-4 flex items-center justify-between gap-4"
        style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
      >
        <div className="flex items-center gap-3.5">
          <div
            className="w-12 h-12 rounded-lg flex items-center justify-center shrink-0"
            style={{ background: 'var(--bg-elevated)', color: 'var(--fg-muted)' }}
          >
            <Clock className="w-6 h-6" />
          </div>
          <div>
            <div className="text-lg font-semibold" style={{ color: 'var(--fg-primary)' }}>
              {pickText(lang, '等待新轨迹落盘，1 秒内自动出红绿灯', 'Awaiting next episode — 1s capture QC ready')}
            </div>
            <div className="text-xs mt-0.5" style={{ color: 'var(--fg-muted)' }}>
              {watcherStatus === 'awaiting_flush'
                ? pickText(lang, '检测到写入中文件，正等待上游录包器刷盘封口…', 'Detected active write — awaiting upstream flush…')
                : pickText(lang, '5 项纯 CPU 秒级检查就绪：同步丢帧 · 画面遮挡失焦 · 飞点卡死 · 发呆抖动 · 覆盖冲突', '5 pure-CPU checks armed: drops/sync · vision · spikes · motion · coverage')}
            </div>
          </div>
        </div>
        <span
          className="mono text-xs px-2.5 py-1 rounded-md border shrink-0"
          style={{ borderColor: 'var(--border-subtle)', color: 'var(--fg-muted)' }}
        >
          READY
        </span>
      </section>
    );
  }

  const style = LIGHT_STYLES[report.light];
  const Icon =
    report.light === 'green' ? CheckCircle2 : report.light === 'yellow' ? AlertTriangle : ShieldAlert;
  const headline = lang === 'zh' ? report.headline_zh : report.headline_en;

  return (
    <section
      data-testid="traffic-light-hero"
      data-light={report.light}
      className="rounded-xl border-2 px-5 py-4 flex flex-col gap-3"
      style={{ background: style.bg, borderColor: style.border }}
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3.5 min-w-0">
          <div
            className="w-12 h-12 rounded-lg flex items-center justify-center shrink-0 text-white"
            style={{ background: style.badgeBg }}
          >
            <Icon className="w-7 h-7" />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className="text-xs font-bold px-2 py-0.5 rounded-md text-white tracking-wide"
                style={{ background: style.badgeBg }}
              >
                {pickText(lang, style.labelZh, style.labelEn)}
              </span>
              <span className="mono text-xs font-semibold tabular-nums" style={{ color: 'var(--fg-secondary)' }}>
                #{report.episode_index} · {report.elapsed_ms.toFixed(0)} ms
              </span>
              {report.forced_override && (
                <span className="text-xs px-2 py-0.5 rounded-md border" style={{ borderColor: style.border, color: style.text }}>
                  {pickText(lang, '已人工放行留痕', 'Manual override')}
                </span>
              )}
            </div>
            <h2 className="text-lg font-bold leading-snug mt-1 break-words" style={{ color: 'var(--fg-primary)' }}>
              {headline}
            </h2>
          </div>
        </div>

        <div className="text-right shrink-0">
          <div className="mono text-3xl font-bold tabular-nums leading-none" style={{ color: style.text }}>
            {report.score}
          </div>
          <div className="text-[11px] mt-1" style={{ color: 'var(--fg-muted)' }}>
            {pickText(lang, '综合分 / 100', 'Score / 100')}
          </div>
        </div>
      </div>

      {report.findings.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {report.findings.slice(0, 4).map((f) => (
            <span
              key={f.rule_id}
              className="text-xs px-2.5 py-1 rounded-md border"
              style={{
                background: 'var(--bg-panel)',
                borderColor: f.severity === 'fail' ? '#ef4444' : '#f59e0b',
                color: 'var(--fg-primary)',
              }}
            >
              {lang === 'zh' ? f.summary_zh : f.summary_en}
            </span>
          ))}
        </div>
      )}

      {reviewPending && (
        <div
          data-testid="review-pending-bar"
          className="pt-2 border-t flex flex-wrap items-center justify-between gap-2"
          style={{ borderColor: 'rgba(239, 68, 68, 0.35)' }}
        >
          <span className="text-xs font-medium" style={{ color: 'var(--fg-primary)' }}>
            {pickText(
              lang,
              '红灯已拦截在暂存区（未污染正式数据集）：按左方向键一键作废重录，或确认强行放行。',
              'Held in staging (dataset untouched): press Left Arrow to discard & retry, or override.',
            )}
          </span>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="text"
              value={overrideReason}
              onChange={(e) => setOverrideReason(e.target.value)}
              data-testid="review-override-reason"
              placeholder={pickText(lang, '放行备注（可选，记入审计）', 'Override reason (optional)')}
              className="px-2.5 py-1.5 rounded-md border text-xs w-48"
              style={{
                background: 'var(--bg-panel)',
                borderColor: 'var(--border-subtle)',
                color: 'var(--fg-primary)',
              }}
            />
            <button
              type="button"
              data-testid="review-discard-btn"
              disabled={busy}
              onClick={onDiscardPending}
              className="px-3.5 py-1.5 rounded-md text-xs font-semibold text-white flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
              style={{ background: '#dc2626' }}
            >
              <RotateCcw className="w-3.5 h-3.5" />
              {pickText(lang, '作废重录 (←)', 'Discard & Retry (←)')}
            </button>
            <button
              type="button"
              data-testid="review-approve-btn"
              disabled={busy}
              onClick={() => {
                onApprovePending?.(overrideReason.trim() || undefined);
                setOverrideReason('');
              }}
              className="px-3 py-1.5 rounded-md text-xs font-medium border flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
              style={{
                background: 'var(--bg-panel)',
                borderColor: 'var(--border-strong)',
                color: 'var(--fg-primary)',
              }}
            >
              <ShieldCheck className="w-3.5 h-3.5" />
              {pickText(lang, '强行放行 (Enter)', 'Force Approve (Enter)')}
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
