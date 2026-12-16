import { useCallback, useEffect, useState } from 'react';
import { Group, Panel, Separator } from 'react-resizable-panels';
import { cockpitApi, IS_STATIC_DEMO } from './cockpit/api';
import { CalibrationSyncModal } from './cockpit/CalibrationSyncModal';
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
  TeleopCommand,
  TelemetryPoint,
} from './cockpit/types';
import { useGamepadTeleop } from './cockpit/useGamepadTeleop';

const KEY_TO_DELTA: Record<string, [number, number, number]> = {
  ArrowUp: [0, 1, 0], w: [0, 1, 0], W: [0, 1, 0],
  ArrowDown: [0, -1, 0], s: [0, -1, 0], S: [0, -1, 0],
  ArrowLeft: [-1, 0, 0], a: [-1, 0, 0], A: [-1, 0, 0],
  ArrowRight: [1, 0, 0], d: [1, 0, 0], D: [1, 0, 0],
  q: [0, 0, -1], Q: [0, 0, -1], e: [0, 0, 1], E: [0, 0, 1],
};

export function App() {
  const [lang, setLang] = useState<Lang>('zh');
  const [theme, setTheme] = useState<'light' | 'dark'>('dark');
  const [snap, setSnap] = useState<SessionSnapshot | null>(null);
  const [frames, setFrames] = useState<Record<string, string>>({});
  const [history, setHistory] = useState<TelemetryPoint[]>([]);
  const [taskPrompt, setTaskPrompt] = useState('pick_cube_to_tray_franka_panda');
  const [handoff, setHandoff] = useState<RoboDataHandoffResult | null>(null);
  const [calibOpen, setCalibOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState('');

  useEffect(() => {
    document.documentElement.classList.toggle('dark', theme === 'dark');
    document.documentElement.classList.toggle('light', theme === 'light');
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
          scene_3d: pkt.scene_3d ?? prev.scene_3d,
          chaos: pkt.chaos,
        };
      });
      if (pkt.state === 'RECORDING' || pkt.state === 'DEGRADED') {
        setHistory((prev) => [...prev.slice(-119), pkt.telemetry]);
      }
    });
  }, [refreshState]);

  const runAction = useCallback(
    async (fn: () => Promise<void>) => {
      setBusy(true); setErrorMsg('');
      try { await fn(); await refreshState(); }
      catch (err) { setErrorMsg(err instanceof Error ? err.message : String(err)); }
      finally { setBusy(false); }
    },
    [refreshState],
  );

  const handleTeleop = useCallback((cmd: TeleopCommand) => {
    void cockpitApi.sendControl(cmd.dx ?? 0, cmd.dy ?? 0, cmd);
  }, []);

  const handleToggleRec = useCallback(() => {
    if (!snap || busy) return;
    if (snap.state === 'ARMED') {
      void runAction(async () => {
        setHistory([]);
        setHandoff(null);
        await cockpitApi.startRecording(taskPrompt);
      });
    } else if (snap.state === 'RECORDING' || snap.state === 'DEGRADED') {
      void runAction(() => cockpitApi.stopRecording());
    }
  }, [snap, busy, runAction, taskPrompt]);

  const gamepad = useGamepadTeleop({
    onTeleop: handleTeleop,
    onToggleRecord: handleToggleRec,
    onResetScene: () => handleTeleop({ reset: true }),
  });

  useEffect(() => {
    const onKeyDown = (evt: KeyboardEvent) => {
      const tag = (evt.target as HTMLElement | null)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      const delta = KEY_TO_DELTA[evt.key];
      if (!delta) return;
      evt.preventDefault();
      if (delta[2] !== 0) {
        void cockpitApi.sendControl(0, 0, { dz: delta[2], mode: 'teleop' });
      } else {
        void cockpitApi.sendControl(delta[0], delta[1]);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, []);

  const handleUpdateChaos = useCallback(
    (patch: Partial<ChaosConfig>) => {
      void runAction(() => cockpitApi.updateChaos(patch));
    },
    [runAction],
  );

  if (!snap) {
    return (
      <div className="h-full flex items-center justify-center mono text-xs" style={{ color: 'var(--fg-muted)' }}>
        {pickText(lang, '正在初始化 RoboCollect 3D 工作站...', 'Initializing RoboCollect 3D Workstation...')}
      </div>
    );
  }

  return (
    <div className="h-full flex flex-col overflow-hidden" style={{ background: 'var(--bg-canvas)' }}>
      <TopPreflightBar
        lang={lang}
        theme={theme}
        appVersion={snap.app_version}
        isStaticDemo={IS_STATIC_DEMO}
        state={snap.state}
        adapter={snap.adapter}
        availableAdapters={snap.available_adapters}
        preflight={snap.preflight}
        syncStatus={snap.sync_status}
        calibration={snap.calibration}
        gamepadConnected={gamepad.connected}
        gamepadName={gamepad.name}
        busy={busy}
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

      {errorMsg && (
        <div
          role="alert"
          className="px-3 py-1 text-xs border-b flex items-center justify-between shrink-0"
          style={{ background: 'var(--danger-soft)', borderColor: 'var(--danger)', color: 'var(--danger)' }}
        >
          <span>{errorMsg}</span>
          <button type="button" onClick={() => setErrorMsg('')} className="underline cursor-pointer">
            {pickText(lang, '关闭', 'Dismiss')}
          </button>
        </div>
      )}

      <main className="flex-1 min-h-0 overflow-hidden">
        <Group orientation="horizontal" className="h-full w-full">
          <Panel defaultSize="74%" minSize="45%">
            <CameraTelemetryStage
              lang={lang}
              state={snap.state}
              adapter={snap.adapter}
              preflight={snap.preflight}
              cameraStatus={snap.camera_status}
              frames={frames}
              jointPreview={snap.joint_preview}
              scene3d={snap.scene_3d}
              calibration={snap.calibration}
              telemetry={snap.telemetry}
              history={history}
              onNudgeControl={(dx, dy) => void cockpitApi.sendControl(dx, dy)}
              onTeleopCommand={handleTeleop}
            />
          </Panel>

          <Separator className="dock-separator-h" />

          <Panel defaultSize="26%" minSize={290}>
            <aside
              className="h-full flex flex-col overflow-y-auto"
              style={{ background: 'var(--bg-panel)' }}
            >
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
                onKillWriter={() => void runAction(() => cockpitApi.killWriterNow())}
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
          </Panel>
        </Group>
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
  );
}
