import { useEffect, useState } from 'react';
import { IS_STATIC_DEMO } from './cockpit/api';
import { DemoCockpit } from './cockpit/DemoCockpit';
import { StationWorkstation } from './station/StationWorkstation';
import type { UiMode } from './station/types';
import { stationApi } from './station/watchApi';
import { WatchWorkstation } from './station/WatchWorkstation';

function initialModeFromEnv(): UiMode | null {
  if (IS_STATIC_DEMO) return 'demo';
  if (typeof window !== 'undefined') {
    const params = new URLSearchParams(window.location.search);
    if (params.get('demo') === '1') return 'demo';
    if (params.get('watch') === '1') return 'watch';
  }
  return null;
}

export function App() {
  const [mode, setMode] = useState<UiMode | null>(() => initialModeFromEnv());

  useEffect(() => {
    if (mode !== null) return;
    let alive = true;
    void stationApi
      .getHealth()
      .then((h) => {
        if (!alive) return;
        const resolved = h.ui_mode === 'watch' || h.ui_mode === 'demo' ? h.ui_mode : 'station';
        setMode(resolved);
      })
      .catch(() => {
        if (alive) setMode('station');
      });
    return () => {
      alive = false;
    };
  }, [mode]);

  if (mode === null) {
    return (
      <div className="h-full flex items-center justify-center mono text-xs" style={{ color: 'var(--fg-muted)' }}>
        Loading RoboCollect Station...
      </div>
    );
  }
  if (mode === 'demo') return <DemoCockpit />;
  if (mode === 'watch') return <WatchWorkstation />;
  return <StationWorkstation />;
}
