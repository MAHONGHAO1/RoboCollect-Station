import { Eye, Moon, RefreshCw, ShieldCheck, Sun, Volume2, VolumeX } from 'lucide-react';
import { motion, MotionConfig } from 'motion/react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { pickText, type Lang } from '../cockpit/i18n';
import { announceEpisodeQC } from './audioFeedback';
import { CameraWallCard } from './CameraWallCard';
import { CoverageHeatmapCard } from './CoverageHeatmapCard';
import { BUTTON_HOVER, BUTTON_TAP, SPRING_TACTILE } from './motionPresets';
import { TrafficLightHero } from './TrafficLightHero';
import type { DeskBoundsInput, EpisodeQCReport, WatchSnapshot } from './types';
import { stationApi } from './watchApi';

const DOT_COLOR: Record<EpisodeQCReport['light'], string> = {
  green: 'var(--ok)',
  yellow: 'var(--warn)',
  red: 'var(--danger)',
};

export function WatchWorkstation() {
  const [lang, setLang] = useState<Lang>('zh');
  const [theme, setTheme] = useState<'dark' | 'light'>('dark');
  const [soundEnabled, setSoundEnabled] = useState(true);
  const [voiceEnabled, setVoiceEnabled] = useState(false);
  const [snap, setSnap] = useState<WatchSnapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const lastAnnouncedRef = useRef<string>('');

  useEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark');
    document.documentElement.classList.toggle('light', theme === 'light');
  }, [theme]);

  const applyWatchSnap = useCallback(
    (next: WatchSnapshot) => {
      setSnap(next);
      const rep = next.latest_report;
      if (!rep) return;
      const key = `${rep.episode_index}:${rep.evaluated_at_iso}`;
      if (key !== lastAnnouncedRef.current) {
        lastAnnouncedRef.current = key;
        const headline = lang === 'zh' ? rep.headline_zh : rep.headline_en;
        announceEpisodeQC(rep.light, headline, lang, { soundEnabled, voiceEnabled });
      }
    },
    [lang, soundEnabled, voiceEnabled],
  );

  useEffect(() => {
    void stationApi
      .getWatchState()
      .then(applyWatchSnap)
      .catch((err) => setErrorMsg(err instanceof Error ? err.message : String(err)));
    return stationApi.subscribeWatch(applyWatchSnap);
  }, [applyWatchSnap]);

  const handlePoll = async () => {
    setBusy(true);
    setErrorMsg('');
    try {
      const res = await stationApi.pollWatchNow();
      applyWatchSnap(res.state);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleCalibrate = async (bounds: DeskBoundsInput) => {
    setBusy(true);
    try {
      await stationApi.calibrateDeskCorners('watch', bounds);
      const fresh = await stationApi.getWatchState();
      setSnap(fresh);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const handleReset = async () => {
    setBusy(true);
    try {
      await stationApi.resetCoverage('watch');
      const fresh = await stationApi.getWatchState();
      setSnap(fresh);
    } finally {
      setBusy(false);
    }
  };

  if (!snap) {
    return (
      <div className="h-full flex items-center justify-center mono text-xs" style={{ color: 'var(--fg-muted)' }}>
        {pickText(lang, '正在连接只读伴侣监工模式...', 'Connecting to read-only Companion Watch...')}
      </div>
    );
  }

  return (
    <MotionConfig reducedMotion="user">
      <div
        data-testid="watch-workstation"
        className="h-full flex flex-col overflow-hidden"
        style={{ background: 'var(--bg-canvas)' }}
      >
        <header
          className="px-4 py-2.5 border-b flex flex-wrap items-center justify-between gap-3 shrink-0"
          style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
        >
          <div className="flex items-center gap-2.5 min-w-0">
            <Eye className="w-4 h-4 shrink-0" style={{ color: 'var(--accent)' }} />
            <span className="font-semibold text-sm">RoboCollect Watch</span>
            <span
              data-testid="watch-readonly-badge"
              className="text-[11px] px-2 py-0.5 rounded-md border flex items-center gap-1"
              style={{ borderColor: 'var(--ok)', color: 'var(--ok)', background: 'var(--ok-soft)' }}
            >
              <ShieldCheck className="w-3 h-3" />
              {pickText(lang, '原目录 100% 只读', '100% Read-Only')}
            </span>
            <span
              title={snap.watch_dir}
              className="mono text-xs truncate max-w-[320px]"
              style={{ color: 'var(--fg-muted)' }}
            >
              {snap.watch_dir.split(/[/\\]/).filter(Boolean).slice(-2).join('/')} ({snap.detected_format})
            </span>
          </div>

          <div className="flex items-center gap-2 text-xs">
            <div
              className="mono tabular-nums px-2.5 py-1 rounded-md border flex items-center gap-2.5"
              style={{ borderColor: 'var(--border-subtle)', background: 'var(--bg-elevated)' }}
            >
              {(['green', 'yellow', 'red'] as const).map((k) => (
                <span key={k} className="inline-flex items-center gap-1">
                  <span className="w-2 h-2 rounded-full inline-block" style={{ background: DOT_COLOR[k] }} />
                  <span>{snap.counts[k]}</span>
                </span>
              ))}
            </div>
            <motion.button
              type="button"
              data-testid="watch-poll-btn"
              disabled={busy}
              whileTap={BUTTON_TAP}
              whileHover={BUTTON_HOVER}
              transition={SPRING_TACTILE}
              onClick={() => void handlePoll()}
              className="px-2.5 py-1 rounded-md border flex items-center gap-1 cursor-pointer"
              style={{ borderColor: 'var(--border-subtle)', color: 'var(--fg-primary)' }}
            >
              <RefreshCw className="w-3.5 h-3.5" />
              {pickText(lang, '立即扫描', 'Scan Now')}
            </motion.button>
            <motion.button
              type="button"
              aria-label="Toggle sound"
              whileTap={BUTTON_TAP}
              transition={SPRING_TACTILE}
              onClick={() => setSoundEnabled((v) => !v)}
              className="px-2 py-1 rounded-md border flex items-center gap-1 cursor-pointer"
              style={{ borderColor: 'var(--border-subtle)', color: soundEnabled ? 'var(--fg-primary)' : 'var(--fg-muted)' }}
            >
              {soundEnabled ? <Volume2 className="w-3.5 h-3.5" /> : <VolumeX className="w-3.5 h-3.5" />}
            </motion.button>
            <motion.button
              type="button"
              whileTap={BUTTON_TAP}
              transition={SPRING_TACTILE}
              onClick={() => setVoiceEnabled((v) => !v)}
              className="px-2 py-1 rounded-md border text-[11px] cursor-pointer"
              style={{ borderColor: voiceEnabled ? 'var(--accent)' : 'var(--border-subtle)' }}
            >
              {pickText(lang, voiceEnabled ? '语音开' : '语音关', voiceEnabled ? 'Voice On' : 'Voice Off')}
            </motion.button>
            <motion.button
              type="button"
              aria-label="Toggle theme"
              whileTap={BUTTON_TAP}
              transition={SPRING_TACTILE}
              onClick={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
              className="p-1.5 rounded-md border cursor-pointer"
              style={{ borderColor: 'var(--border-subtle)' }}
            >
              {theme === 'dark' ? <Sun className="w-3.5 h-3.5" /> : <Moon className="w-3.5 h-3.5" />}
            </motion.button>
            <motion.button
              type="button"
              aria-label="Toggle language"
              whileTap={BUTTON_TAP}
              transition={SPRING_TACTILE}
              onClick={() => setLang((l) => (l === 'zh' ? 'en' : 'zh'))}
              className="px-2 py-1 rounded-md border mono cursor-pointer"
              style={{ borderColor: 'var(--border-subtle)' }}
            >
              {lang === 'zh' ? 'EN' : '中'}
            </motion.button>
          </div>
        </header>

        {errorMsg && (
          <div role="alert" className="px-4 py-1.5 text-xs border-b" style={{ background: 'var(--danger-soft)', color: 'var(--danger)' }}>
            {errorMsg}
          </div>
        )}

        <main className="flex-1 min-h-0 p-4 grid grid-cols-1 lg:grid-cols-12 gap-4 overflow-y-auto">
          <div className="lg:col-span-8 flex flex-col gap-4 min-h-0">
            <TrafficLightHero
              lang={lang}
              theme={theme}
              report={snap.latest_report}
              reviewPending={false}
              busy={busy}
              watcherStatus={snap.watcher_status}
            />
            <CameraWallCard
              lang={lang}
              cameras={[]}
              frames={snap.preview_frames}
              subtitle={pickText(lang, '最新一集抽样关键帧', 'Latest episode keyframe preview')}
            />
          </div>

          <aside className="lg:col-span-4 flex flex-col gap-4 min-h-0">
            <CoverageHeatmapCard
              lang={lang}
              theme={theme}
              coverage={snap.coverage}
              deskBounds={snap.desk_bounds}
              busy={busy}
              onCalibrateCorners={(b) => void handleCalibrate(b)}
              onResetCoverage={() => void handleReset()}
            />

            <section
              className="rounded-xl border p-4 flex flex-col gap-2 flex-1 min-h-[180px] overflow-y-auto"
              style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
            >
              <h3 className="text-sm font-semibold" style={{ color: 'var(--fg-primary)' }}>
                {pickText(lang, `旁路质检账本 (${snap.ledger.length})`, `QC Ledger (${snap.ledger.length})`)}
              </h3>
              {snap.ledger.length === 0 ? (
                <p className="text-xs" style={{ color: 'var(--fg-muted)' }}>
                  {pickText(lang, '暂无记录，外部录包器落盘新轨迹后会自动出现。', 'No records yet — new episodes will appear automatically.')}
                </p>
              ) : (
                <div className="flex flex-col gap-1.5">
                  {[...snap.ledger].reverse().slice(0, 15).map((item) => (
                    <motion.div
                      key={`${item.episode_index}-${item.evaluated_at_iso}`}
                      data-testid={`watch-ledger-ep-${item.episode_index}`}
                      initial={{ opacity: 0, x: -4 }}
                      animate={{ opacity: 1, x: 0 }}
                      transition={SPRING_TACTILE}
                      className="rounded-lg border px-2.5 py-1.5 text-xs flex items-center justify-between gap-2"
                      style={{ background: 'var(--bg-canvas)', borderColor: 'var(--border-subtle)' }}
                    >
                      <span className="truncate inline-flex items-center gap-1.5 min-w-0">
                        <span
                          className="w-2 h-2 rounded-full shrink-0"
                          style={{ background: DOT_COLOR[item.light] }}
                        />
                        <span className="mono shrink-0" style={{ color: 'var(--fg-secondary)' }}>
                          #{item.episode_index}
                        </span>
                        <span className="truncate">{lang === 'zh' ? item.headline_zh : item.headline_en}</span>
                      </span>
                      <span className="mono tabular-nums shrink-0 font-semibold" style={{ color: DOT_COLOR[item.light] }}>
                        {item.score}
                      </span>
                    </motion.div>
                  ))}
                </div>
              )}
            </section>
          </aside>
        </main>
      </div>
    </MotionConfig>
  );
}
