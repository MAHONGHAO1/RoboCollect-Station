import { ChaosSandboxCard } from '../cockpit/ChaosSandboxCard';
import { EpisodeLedgerCard } from '../cockpit/EpisodeLedgerCard';
import type { Lang } from '../cockpit/i18n';
import { RecordingControlCard } from '../cockpit/RecordingControlCard';
import { RoboDataHandoffCard } from '../cockpit/RoboDataHandoffCard';
import type { ChaosConfig, RoboDataHandoffResult, SessionSnapshot } from '../cockpit/types';

interface StationOpsRailProps {
  lang: Lang;
  snap: SessionSnapshot;
  taskPrompt: string;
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

export function StationOpsRail({
  lang,
  snap,
  taskPrompt,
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
}: StationOpsRailProps) {
  return (
    <div
      className="rounded-xl border overflow-hidden"
      style={{ background: 'var(--bg-panel)', borderColor: 'var(--border-subtle)' }}
    >
      <RecordingControlCard
        lang={lang}
        state={snap.state}
        taskPrompt={taskPrompt}
        episodesCount={snap.episodes.length}
        busy={busy}
        onTaskPromptChange={onTaskPromptChange}
        onStart={onStart}
        onStop={onStop}
        onRecover={onRecover}
        onDiscardLast={onDiscardLast}
      />
      <ChaosSandboxCard
        lang={lang}
        state={snap.state}
        chaos={snap.chaos}
        busy={busy}
        onUpdateChaos={onUpdateChaos}
        onKillWriter={onKillWriter}
      />
      <RoboDataHandoffCard
        lang={lang}
        state={snap.state}
        outputDir={snap.output_dir}
        episodesCount={snap.episodes.length}
        handoff={handoff}
        busy={busy}
        onCheckRoboData={onCheckRoboData}
      />
      <EpisodeLedgerCard
        lang={lang}
        episodes={snap.episodes}
        quarantinedRuns={snap.quarantined_runs}
        incidents={snap.incidents}
      />
    </div>
  );
}
