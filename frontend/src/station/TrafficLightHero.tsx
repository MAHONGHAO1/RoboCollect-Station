import { AlertTriangle, CheckCircle2, Clock, RotateCcw, ShieldAlert, ShieldCheck } from 'lucide-react';
import { AnimatePresence, motion } from 'motion/react';
import { useState } from 'react';
import { pickText, type Lang } from '../cockpit/i18n';
import { getTrafficLightPalette, type StationTheme } from './heatmapPalette';
import { BUTTON_HOVER, BUTTON_TAP, EASE_DRAWER, SPRING_HERO, SPRING_TACTILE } from './motionPresets';
import type { EpisodeQCReport } from './types';

interface TrafficLightHeroProps {
  lang: Lang;
  theme?: StationTheme;
  report: EpisodeQCReport | null;
  reviewPending: boolean;
  busy: boolean;
  watcherStatus?: string;
  onDiscardPending?: () => void;
  onApprovePending?: (reason?: string) => void;
}

export function TrafficLightHero({
  lang,
  theme = 'dark',
  report,
  reviewPending,
  busy,
  watcherStatus,
  onDiscardPending,
  onApprovePending,
}: TrafficLightHeroProps) {
  const reviewKey = `${reviewPending ? '1' : '0'}:${report?.episode_index ?? 'none'}`;
  const [prevReviewKey, setPrevReviewKey] = useState(reviewKey);
  const [overrideReason, setOverrideReason] = useState('');
  if (prevReviewKey !== reviewKey) {
    setPrevReviewKey(reviewKey);
    if (overrideReason !== '') setOverrideReason('');
  }
  if (!report) {
    return (
      <motion.section
        data-testid="traffic-light-hero"
        initial={{ opacity: 0, y: -4 }}
        animate={{ opacity: 1, y: 0 }}
        transition={SPRING_HERO}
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
                ? pickText(lang, '检测到写入中文件或 LeRobot v3.0 未封口分片，正等待上游刷盘或结束会话后自动出灯…', 'Detected active write or unfinalized LeRobot v3.0 chunk — awaiting rollover or finalize()…')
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
      </motion.section>
    );
  }

  const palette = getTrafficLightPalette(report.light, theme);
  const Icon =
    report.light === 'green' ? CheckCircle2 : report.light === 'yellow' ? AlertTriangle : ShieldAlert;
  const headline = lang === 'zh' ? report.headline_zh : report.headline_en;
  const heroKey = `${report.episode_index}-${report.light}-${report.forced_override}`;

  return (
    <motion.section
      key={heroKey}
      data-testid="traffic-light-hero"
      data-light={report.light}
      initial={{ opacity: 0.72, y: -5, scale: 0.99 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      transition={SPRING_HERO}
      className="rounded-xl border-2 px-5 py-4 flex flex-col gap-3"
      style={{ background: palette.surface, borderColor: palette.border }}
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3.5 min-w-0">
          <motion.div
            initial={{ scale: 0.88, opacity: 0.7 }}
            animate={{ scale: 1, opacity: 1 }}
            transition={SPRING_TACTILE}
            className="w-12 h-12 rounded-lg flex items-center justify-center shrink-0"
            style={{ background: palette.badgeBg, color: palette.badgeInk }}
          >
            <Icon className="w-7 h-7" />
          </motion.div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span
                className="text-xs font-bold px-2 py-0.5 rounded-md tracking-wide"
                style={{ background: palette.badgeBg, color: palette.badgeInk }}
              >
                {pickText(lang, palette.labelZh, palette.labelEn)}
              </span>
              <span className="mono text-xs font-semibold tabular-nums" style={{ color: 'var(--fg-secondary)' }}>
                #{report.episode_index} · {report.elapsed_ms.toFixed(0)} ms
              </span>
              {report.forced_override && (
                <span
                  className="text-xs px-2 py-0.5 rounded-md border"
                  style={{ borderColor: palette.chipBorder, color: palette.ink }}
                >
                  {pickText(lang, '已人工放行留痕', 'Manual override')}
                </span>
              )}
            </div>
            <h2 className="text-lg font-bold leading-snug mt-1 break-words" style={{ color: 'var(--fg-primary)' }}>
              {headline}
            </h2>
          </div>
        </div>

        <motion.div
          key={`score-${report.episode_index}-${report.score}`}
          initial={{ scale: 0.92, opacity: 0.6 }}
          animate={{ scale: 1, opacity: 1 }}
          transition={SPRING_TACTILE}
          className="text-right shrink-0"
        >
          <div className="mono text-3xl font-bold tabular-nums leading-none" style={{ color: palette.ink }}>
            {report.score}
          </div>
          <div className="text-[11px] mt-1" style={{ color: 'var(--fg-muted)' }}>
            {pickText(lang, '综合分 / 100', 'Score / 100')}
          </div>
        </motion.div>
      </div>

      {report.findings.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {report.findings.slice(0, 4).map((f, idx) => (
            <motion.span
              key={`${f.rule_id}-${idx}`}
              initial={{ opacity: 0, y: 4 }}
              animate={{ opacity: 1, y: 0 }}
              transition={{ ...SPRING_TACTILE, delay: idx * 0.03 }}
              className="text-xs px-2.5 py-1 rounded-md border"
              style={{
                background: 'var(--bg-panel)',
                borderColor: f.severity === 'fail' ? 'var(--danger)' : 'var(--warn)',
                color: 'var(--fg-primary)',
              }}
            >
              {lang === 'zh' ? f.summary_zh : f.summary_en}
            </motion.span>
          ))}
        </div>
      )}

      <AnimatePresence initial={false}>
        {reviewPending && (
          <motion.div
            data-testid="review-pending-bar"
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            transition={EASE_DRAWER}
            className="overflow-hidden pt-2 border-t flex flex-wrap items-center justify-between gap-2"
            style={{ borderColor: palette.divider }}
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
              <motion.button
                type="button"
                data-testid="review-discard-btn"
                disabled={busy}
                whileTap={BUTTON_TAP}
                whileHover={BUTTON_HOVER}
                transition={SPRING_TACTILE}
                onClick={() => {
                  setOverrideReason('');
                  onDiscardPending?.();
                }}
                className="px-3.5 py-1.5 rounded-md text-xs font-semibold text-white flex items-center gap-1.5 cursor-pointer disabled:opacity-50"
                style={{ background: '#dc2626' }}
              >
                <RotateCcw className="w-3.5 h-3.5" />
                {pickText(lang, '作废重录 (←)', 'Discard & Retry (←)')}
              </motion.button>
              <motion.button
                type="button"
                data-testid="review-approve-btn"
                disabled={busy}
                whileTap={BUTTON_TAP}
                whileHover={BUTTON_HOVER}
                transition={SPRING_TACTILE}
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
              </motion.button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.section>
  );
}
