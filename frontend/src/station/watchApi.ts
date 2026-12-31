import type { DeskBoundsInput, HealthResponse, WatchSnapshot } from './types';

async function postJson<T>(url: string, body?: unknown): Promise<T> {
  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(String((data as { detail?: string }).detail || `HTTP ${res.status}`));
  }
  return data as T;
}

export const stationApi = {
  async getHealth(): Promise<HealthResponse> {
    const res = await fetch('/api/health');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as HealthResponse;
  },

  async getWatchState(): Promise<WatchSnapshot> {
    const res = await fetch('/api/watch/state');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    return (await res.json()) as WatchSnapshot;
  },

  async pollWatchNow(): Promise<{ evaluated: number; state: WatchSnapshot }> {
    return postJson('/api/watch/poll');
  },

  async calibrateDeskCorners(mode: 'watch' | 'station', corners: DeskBoundsInput): Promise<void> {
    const url = mode === 'watch' ? '/api/watch/calibrate-corners' : '/api/qc/calibrate-corners';
    await postJson(url, corners);
  },

  async resetCoverage(mode: 'watch' | 'station', task?: string): Promise<void> {
    const url = mode === 'watch' ? '/api/watch/reset-coverage' : '/api/qc/reset-coverage';
    await postJson(url, task ? { task } : {});
  },

  async discardPendingReview(): Promise<void> {
    await postJson('/api/recording/review/discard');
  },

  async approvePendingReview(reason = 'operator_manual_override'): Promise<void> {
    await postJson('/api/recording/review/approve', { reason });
  },

  subscribeWatch(onState: (snap: WatchSnapshot) => void): () => void {
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/watch`);
    ws.onmessage = (evt) => {
      try {
        const parsed = JSON.parse(String(evt.data)) as WatchSnapshot & { type?: string };
        if (parsed.type === 'watch_state') {
          onState(parsed);
        }
      } catch {
        // Ignore malformed packets
      }
    };
    return () => ws.close();
  },
};
