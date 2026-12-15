import { useCallback, useEffect, useState } from 'react';
import { cockpitApi, IS_STATIC_DEMO } from './cockpit/api';
import { CameraTelemetryStage } from './cockpit/CameraTelemetryStage';
import { ChaosSandboxCard } from './cockpit/ChaosSandboxCard';
import { EpisodeLedgerCard } from './cockpit/EpisodeLedgerCard';
import { pickText, type Lang } from './cockpit/i18n';
import { RecordingControlCard } from './cockpit/RecordingControlCard';
import { RoboDataHandoffCard } from './cockpit/RoboDataHandoffCard';
import { TopPreflightBar } from './cockpit/TopPreflightBar';
import type {
  ChaosConfig,
  RoboDataHandoffResult,
  SessionSnapshot,
  TelemetryPoint,
} from './cockpit/types';

const KEY_TO_DELTA: Record<string, [number, number]> = {
  ArrowUp: [0, 1],
  w: [0, 1],
  W: [0, 1],
  ArrowDown: [0, -1],
  s: [0, -1],
  S: [0, -1],
  ArrowLeft: [-1, 0],
  a: [-1, 0],
  A: [-1, 0],
  ArrowRight: [1, 0],
  d: [1, 0],
  D: [1, 0],
};

export function App() {
  const [lang, setLang] = useState<Lang>('zh');
  const [theme, setTheme] = useState<'light' | 'dark'>('light');
  const [snap, setSnap] = useState<SessionSnapshot | null>(null);
  const [frames, setFrames] = useState<Record<string, string>>({});
  const [history, setHistory] = useState<TelemetryPoint[]>([]);
  const [taskPrompt, setTaskPrompt] = useState('pick_and_place_demo');
  const [handoff, setHandoff] = useState<RoboDataHandoffResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');
  const [hasChaosTriggered, setHasChaosTriggered] = useState(false);

  useEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark');
  }, [theme]);

  const refreshState = useCallback(async () => {
    try {
      const next = await cockpitApi.getState();
      setSnap(next);
      setTaskPrompt(next.task_prompt);
      if (next.telemetry_history.length > 0) setHistory(next.telemetry_history);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : String(err));
    }
  }, []);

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
      if (pkt.state === 'RECORDING' || pkt.state === 'DEGRADED') {
        setHistory((prev) => [...prev.slice(-119), pkt.telemetry]);
      }
    });
  }, [refreshState]);

  useEffect(() => {
    const onKeyDown = (evt: KeyboardEvent) => {
      const tag = (evt.target as HTMLElement | null)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      const delta = KEY_TO_DELTA[evt.key];
      if (!delta) return;
      evt.preventDefault();
      void cockpitApi.sendControl(delta[0], delta[1]);
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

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

  const handleUpdateChaos = useCallback(
    (patch: Partial<ChaosConfig>) => {
      setHasChaosTriggered(true);
      void runAction(() => cockpitApi.updateChaos(patch));
    },
    [runAction],
  );

  if (!snap) {
    return (
      <div className="h-full flex items-center justify-center text-sm" style={{ color: 'var(--fg-muted)' }}>
        {pickText(lang, '正在连接 RoboCollect Station...', 'Connecting to RoboCollect Station...')}
      </div>
    );
  }

  return (
    <div className="h-full flex flex-col overflow-hidden">
      <TopPreflightBar
        lang={lang}
        theme={theme}
        appVersion={snap.app_version}
        isStaticDemo={IS_STATIC_DEMO}
        state={snap.state}
        adapter={snap.adapter}
        availableAdapters={snap.available_adapters}
        preflight={snap.preflight}
        busy={busy}
        onToggleTheme={() => setTheme((t) => (t === 'dark' ? 'light' : 'dark'))}
        onToggleLang={() => setLang((l) => (l === 'zh' ? 'en' : 'zh'))}
        onSelectAdapter={(adapterId) =>
          void runAction(async () => {
            setFrames({});
            await cockpitApi.updateConfig({ adapter_id: adapterId });
          })
        }
        onSelectEnv={(envId) =>
          void runAction(async () => {
            setFrames({});
            await cockpitApi.updateConfig({ env_id: envId });
          })
        }
        onRunPreflight={() =>
          void runAction(async () => {
            await cockpitApi.runPreflight();
          })
        }
      />

      {errorMsg && (
        <div
          role="alert"
          className="px-4 py-1.5 text-xs border-b flex items-center justify-between"
          style={{ background: 'var(--danger-soft)', borderColor: 'var(--danger)', color: 'var(--danger)' }}
        >
          <span>{errorMsg}</span>
          <button type="button" onClick={() => setErrorMsg('')} className="underline cursor-pointer">
            {pickText(lang, '关闭', 'Dismiss')}
          </button>
        </div>
      )}

      <main className="flex-1 min-h-0 p-4 flex flex-col lg:flex-row gap-4 overflow-hidden">
        <CameraTelemetryStage
          lang={lang}
          state={snap.state}
          adapter={snap.adapter}
          preflight={snap.preflight}
          cameraStatus={snap.camera_status}
          frames={frames}
          jointPreview={snap.joint_preview}
          telemetry={snap.telemetry}
          history={history}
          episodesCount={snap.episodes.length}
          hasChaosTriggered={hasChaosTriggered}
          onNudgeControl={(dx, dy) => void cockpitApi.sendControl(dx, dy)}
        />

        <aside className="w-full lg:w-[360px] shrink-0 flex flex-col gap-3 overflow-y-auto pl-0.5">
          <RecordingControlCard
            lang={lang}
            state={snap.state}
            taskPrompt={taskPrompt}
            episodesCount={snap.episodes.length}
            busy={busy}
            onTaskPromptChange={setTaskPrompt}
            onStart={() =>
              void runAction(async () => {
                setHistory([]);
                setHandoff(null);
                await cockpitApi.startRecording(taskPrompt);
              })
            }
            onStop={() => void runAction(() => cockpitApi.stopRecording())}
            onRecover={() => void runAction(() => cockpitApi.recoverQuarantine())}
            onDiscardLast={() =>
              void runAction(async () => {
                setHandoff(null);
                await cockpitApi.discardLast();
              })
            }
          />
          <ChaosSandboxCard
            lang={lang}
            state={snap.state}
            chaos={snap.chaos}
            busy={busy}
            onUpdateChaos={handleUpdateChaos}
            onKillWriter={() => {
              setHasChaosTriggered(true);
              void runAction(() => cockpitApi.killWriterNow());
            }}
          />
          <RoboDataHandoffCard
            lang={lang}
            state={snap.state}
            outputDir={snap.output_dir}
            episodesCount={snap.episodes.length}
            handoff={handoff}
            busy={busy}
            onCheckRoboData={() =>
              void runAction(async () => {
                setHandoff(await cockpitApi.handoffRoboData());
              })
            }
          />
          <EpisodeLedgerCard
            lang={lang}
            episodes={snap.episodes}
            quarantinedRuns={snap.quarantined_runs}
            incidents={snap.incidents}
          />
        </aside>
      </main>
    </div>
  );
}
