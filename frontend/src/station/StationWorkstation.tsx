import { Volume2, VolumeX } from 'lucide-react';
import { motion, MotionConfig } from 'motion/react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { cockpitApi, IS_STATIC_DEMO } from '../cockpit/api';
import { CalibrationSyncModal } from '../cockpit/CalibrationSyncModal';
import { pickText, type Lang } from '../cockpit/i18n';
import { TopPreflightBar } from '../cockpit/TopPreflightBar';
import type { ChaosConfig, RoboDataHandoffResult, SessionSnapshot } from '../cockpit/types';
import { announceEpisodeQC } from './audioFeedback';
import { CameraWallCard } from './CameraWallCard';
import { CoverageHeatmapCard } from './CoverageHeatmapCard';
import { BUTTON_TAP, SPRING_TACTILE } from './motionPresets';
import { StationOpsRail } from './StationOpsRail';
import { TrafficLightHero } from './TrafficLightHero';
import type { DeskBoundsInput } from './types';
import { stationApi } from './watchApi';

export function StationWorkstation() {
  const [lang, setLang] = useState<Lang>('zh');
  const [theme, setTheme] = useState<'light' | 'dark'>('dark');
  const [soundEnabled, setSoundEnabled] = useState(true);
  const [voiceEnabled, setVoiceEnabled] = useState(false);
  const [snap, setSnap] = useState<SessionSnapshot | null>(null);
  const [frames, setFrames] = useState<Record<string, string>>({});
  const [taskPrompt, setTaskPrompt] = useState('pick_and_place_real');
  const [handoff, setHandoff] = useState<RoboDataHandoffResult | null>(null);
  const [calibOpen, setCalibOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const lastReportRef = useRef<string>('');

  useEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark');
    document.documentElement.classList.toggle('light', theme === 'light');
  }, [theme]);

  const refreshState = useCallback(async () => {
    try {
      const next = await cockpitApi.getState();
      setSnap(next);
      setTaskPrompt(next.task_prompt);
      const rep = next.pending_review ?? next.latest_qc_report;
      if (rep) {
        const key = `${rep.episode_index}:${rep.evaluated_at_iso}:${rep.forced_override}`;
        if (key !== lastReportRef.current) {
          lastReportRef.current = key;
          const line = lang === 'zh' ? rep.headline_zh : rep.headline_en;
          announceEpisodeQC(rep.light, line, lang, { soundEnabled, voiceEnabled });
        }
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  }, [lang, soundEnabled, voiceEnabled]);

  useEffect(() => {
    void refreshState();
    return cockpitApi.subscribeTelemetry((pkt) => {
      if (pkt.frames) setFrames(pkt.frames);
      setSnap((prev) => {
        if (!prev) return prev;
        if (prev.state !== pkt.state || prev.episodes.length !== pkt.episodes_count) {
          void refreshState();
        }
        return {
          ...prev,
          state: pkt.state,
          telemetry: pkt.telemetry,
          camera_status: pkt.camera_status,
          joint_preview: pkt.joint_preview,
          chaos: pkt.chaos,
        };
      });
    });
  }, [refreshState]);

  const runAction = useCallback(
    async (fn: () => Promise<void>) => {
      setBusy(true);
      setErrorMsg('');
      try {
        await fn();
        await refreshState();
      } catch (err) {
        setErrorMsg(err instanceof Error ? err.message : String(err));
      } finally {
        setBusy(false);
      }
    },
    [refreshState],
  );

  useEffect(() => {
    const onKeyDown = (evt: KeyboardEvent) => {
      const tag = (evt.target as HTMLElement | null)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT' || tag === 'BUTTON') return;
      const st = snap?.state;
      if (st === 'REVIEW_PENDING' && evt.key === 'ArrowLeft') {
        evt.preventDefault();
        void runAction(() => stationApi.discardPendingReview());
      } else if (st === 'REVIEW_PENDING' && evt.key === 'Enter') {
        evt.preventDefault();
        void runAction(() => stationApi.approvePendingReview('hotkey_enter_override'));
      } else if (evt.key === ' ') {
        if (st === 'ARMED') {
          evt.preventDefault();
          void runAction(async () => { setHandoff(null); await cockpitApi.startRecording(taskPrompt); });
        } else if (st === 'RECORDING' || st === 'DEGRADED') {
          evt.preventDefault();
          void runAction(() => cockpitApi.stopRecording());
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [snap?.state, taskPrompt, runAction]);

  const handleUpdateChaos = useCallback((patch: Partial<ChaosConfig>) => {
    void runAction(() => cockpitApi.updateChaos(patch));
  }, [runAction]);

  if (!snap) {
    return (
      <div className="h-full flex items-center justify-center mono text-xs" style={{ color: 'var(--fg-muted)' }}>
        {pickText(lang, '正在初始化 RoboCollect 真机工位站...', 'Initializing RoboCollect Station...')}
      </div>
    );
  }

  const activeReport = snap.pending_review ?? snap.latest_qc_report ?? null;
  const jp = snap.joint_preview;
  const liveUv: [number, number] | null = jp.length >= 2
    ? [jp[0], jp.slice(1, Math.min(4, jp.length)).reduce((a, b) => a + b, 0) / Math.min(3, jp.length - 1)]
    : null;

  return (
    <MotionConfig reducedMotion="user">
    <div data-testid="station-workstation" className="h-full flex flex-col overflow-hidden" style={{ background: 'var(--bg-canvas)' }}>
      <TopPreflightBar
        lang={lang} theme={theme} appVersion={snap.app_version} isStaticDemo={IS_STATIC_DEMO}
        state={snap.state} adapter={snap.adapter} availableAdapters={snap.available_adapters}
        preflight={snap.preflight} syncStatus={snap.sync_status} calibration={snap.calibration}
        gamepadConnected={false} gamepadName="" busy={busy}
        onToggleTheme={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
        onToggleLang={() => setLang((l) => (l === 'zh' ? 'en' : 'zh'))}
        onSelectAdapter={(adapterId) =>
          void runAction(async () => { setFrames({}); await cockpitApi.updateConfig({ adapter_id: adapterId }); })
        }
        onSelectEnv={(envId) =>
          void runAction(async () => { setFrames({}); await cockpitApi.updateConfig({ env_id: envId }); })
        }
        onRunPreflight={() => void runAction(async () => { await cockpitApi.runPreflight(); })}
        onOpenCalibModal={() => setCalibOpen(true)}
      />

      {snap.preflight && !snap.preflight.passed && (
        <div
          data-testid="preflight-failure-banner"
          className="px-4 py-1.5 border-b text-xs flex flex-wrap items-center gap-x-4 gap-y-1 shrink-0"
          style={{ background: 'var(--danger-soft)', borderColor: 'var(--danger)', color: 'var(--danger)' }}
        >
          <span className="font-semibold">
            {pickText(lang, '班前体检未通过，录制门禁已锁定：', 'Preflight blocked — recording locked:')}
          </span>
          {snap.preflight.checks
            .filter((c) => !c.passed)
            .map((c) => (
              <span key={c.check_id} className="mono text-[11px]">
                [{c.check_id}] {c.summary}
              </span>
            ))}
        </div>
      )}

      {errorMsg && (
        <div
          role="alert"
          className="px-4 py-1 text-xs border-b flex items-center justify-between shrink-0"
          style={{ background: 'var(--danger-soft)', borderColor: 'var(--danger)', color: 'var(--danger)' }}
        >
          <span>{errorMsg}</span>
          <button type="button" onClick={() => setErrorMsg('')} className="underline cursor-pointer">
            {pickText(lang, '关闭', 'Dismiss')}
          </button>
        </div>
      )}

      <main className="flex-1 min-h-0 p-4 grid grid-cols-1 lg:grid-cols-12 gap-4 overflow-y-auto">
        <div className="lg:col-span-8 flex flex-col gap-4 min-h-0">
          <div className="flex items-center justify-between gap-2 text-xs">
            <span className="mono tabular-nums" style={{ color: 'var(--fg-muted)' }}>
              {snap.telemetry.actual_fps.toFixed(1)} Hz · Q={snap.telemetry.queue_depth}/{snap.telemetry.queue_capacity} ·
              drop={snap.telemetry.frames_dropped} · RSS={(snap.telemetry.writer_rss_mb || snap.telemetry.parent_rss_mb).toFixed(0)}MB
            </span>
            <div className="flex items-center gap-1.5">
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
                {pickText(lang, '提示音', 'Chime')}
              </motion.button>
              <motion.button
                type="button"
                whileTap={BUTTON_TAP}
                transition={SPRING_TACTILE}
                onClick={() => setVoiceEnabled((v) => !v)}
                className="px-2 py-1 rounded-md border cursor-pointer"
                style={{ borderColor: voiceEnabled ? 'var(--accent)' : 'var(--border-subtle)' }}
              >
                {pickText(lang, voiceEnabled ? '语音播报: 开' : '语音播报: 关', voiceEnabled ? 'Voice: On' : 'Voice: Off')}
              </motion.button>
            </div>
          </div>

          <TrafficLightHero
            lang={lang}
            theme={theme}
            report={activeReport}
            reviewPending={snap.state === 'REVIEW_PENDING'}
            busy={busy}
            onDiscardPending={() => void runAction(() => stationApi.discardPendingReview())}
            onApprovePending={(reason) => void runAction(() => stationApi.approvePendingReview(reason))}
          />

          <CameraWallCard
            lang={lang}
            cameras={snap.adapter.cameras}
            cameraStatus={snap.camera_status}
            frames={frames}
            subtitle={`pid=${snap.telemetry.writer_pid || 'idle'} · cap=${snap.telemetry.frames_captured}`}
          />
        </div>

        <aside className="lg:col-span-4 flex flex-col gap-3 min-h-0 overflow-y-auto">
          <CoverageHeatmapCard
            lang={lang}
            theme={theme}
            coverage={snap.coverage ?? null}
            deskBounds={snap.desk_bounds ?? null}
            liveUv={liveUv}
            busy={busy}
            onCalibrateCorners={(b: DeskBoundsInput) =>
              void runAction(() => stationApi.calibrateDeskCorners('station', b))
            }
            onResetCoverage={() => void runAction(() => stationApi.resetCoverage('station'))}
          />
          <StationOpsRail
            lang={lang}
            snap={snap}
            taskPrompt={taskPrompt}
            handoff={handoff}
            busy={busy}
            onTaskPromptChange={setTaskPrompt}
            onStart={() =>
              void runAction(async () => { setHandoff(null); await cockpitApi.startRecording(taskPrompt); })
            }
            onStop={() => void runAction(() => cockpitApi.stopRecording())}
            onRecover={() => void runAction(() => cockpitApi.recoverQuarantine())}
            onDiscardLast={() =>
              void runAction(async () => { setHandoff(null); await cockpitApi.discardLast(); })
            }
            onUpdateChaos={handleUpdateChaos}
            onKillWriter={() => void runAction(() => cockpitApi.killWriterNow())}
            onCheckRoboData={() =>
              void runAction(async () => { setHandoff(await cockpitApi.handoffRoboData()); })
            }
          />
        </aside>
      </main>

      <CalibrationSyncModal
        lang={lang}
        open={calibOpen}
        syncStatus={snap.sync_status}
        calibration={snap.calibration}
        strictGate={Boolean(snap.strict_calib_sync)}
        busy={busy}
        onClose={() => setCalibOpen(false)}
        onToggleStrictGate={(enabled) =>
          void runAction(async () => {
            await cockpitApi.updateConfig({ strict_calib_sync: enabled });
          })
        }
        onVerifySim={() => cockpitApi.verifySimCharuco()}
        onDetectLive={() => cockpitApi.detectLiveCharuco()}
      />
    </div>
    </MotionConfig>
  );
}
