import { StaticEdgeSimulator } from '../demo/StaticEdgeSimulator';
import type {
  ChaosConfig,
  LiveCharucoDetectResult,
  PreflightReport,
  RoboDataHandoffResult,
  SessionSnapshot,
  SessionState,
  TeleopCommand,
  TelemetryWsPacket,
  VirtualCharucoResult,
} from './types';

export const IS_STATIC_DEMO = typeof __STATIC_DEMO__ !== 'undefined' && Boolean(__STATIC_DEMO__);
export const CALIBRATION_BOARD_URL = '/api/calibration/board.png';

let staticSim: StaticEdgeSimulator | null = null;
let activeWs: WebSocket | null = null;

function getSim(): StaticEdgeSimulator {
  if (!staticSim) staticSim = new StaticEdgeSimulator();
  return staticSim;
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(String((data as { detail?: string }).detail || `HTTP ${res.status}`));
  }
  return data as T;
}

export const cockpitApi = {
  async getState(): Promise<SessionSnapshot> {
    if (IS_STATIC_DEMO) return getSim().snapshot();
    return requestJson<SessionSnapshot>('/api/state');
  },

  async updateConfig(patch: {
    adapter_id?: string;
    sink_id?: string;
    env_id?: string;
    fps?: number;
    task_prompt?: string;
    strict_calib_sync?: boolean;
  }): Promise<SessionSnapshot> {
    if (IS_STATIC_DEMO) return getSim().configure(patch);
    return requestJson<SessionSnapshot>('/api/config', {
      method: 'POST',
      body: JSON.stringify(patch),
    });
  },

  async runPreflight(): Promise<{ preflight: PreflightReport; state: SessionState }> {
    if (IS_STATIC_DEMO) return getSim().runPreflight();
    return requestJson('/api/preflight', { method: 'POST' });
  },

  async startRecording(taskPrompt: string): Promise<void> {
    if (IS_STATIC_DEMO) {
      getSim().startRecording(taskPrompt);
      return;
    }
    await requestJson('/api/recording/start', {
      method: 'POST',
      body: JSON.stringify({ task_prompt: taskPrompt }),
    });
  },

  async stopRecording(): Promise<void> {
    if (IS_STATIC_DEMO) {
      getSim().stopRecording();
      return;
    }
    await requestJson('/api/recording/stop', { method: 'POST' });
  },

  async discardLast(): Promise<void> {
    if (IS_STATIC_DEMO) {
      getSim().discardLast();
      return;
    }
    await requestJson('/api/recording/discard-last', { method: 'POST' });
  },

  async recoverQuarantine(): Promise<void> {
    if (IS_STATIC_DEMO) {
      getSim().recover();
      return;
    }
    await requestJson('/api/recovery', { method: 'POST' });
  },

  async updateChaos(patch: Partial<ChaosConfig>): Promise<void> {
    if (IS_STATIC_DEMO) {
      getSim().updateChaos(patch);
      return;
    }
    await requestJson('/api/chaos', {
      method: 'POST',
      body: JSON.stringify(patch),
    });
  },

  async killWriterNow(): Promise<void> {
    if (IS_STATIC_DEMO) {
      getSim().killWriterNow();
      return;
    }
    await requestJson('/api/chaos/kill-writer', { method: 'POST' });
  },

  async sendControl(dx: number, dy: number, extra?: TeleopCommand): Promise<void> {
    const payload: TeleopCommand = extra ? { ...extra } : { dx, dy };
    if (extra && (dx !== 0 || dy !== 0)) {
      payload.dx = dx;
      payload.dy = dy;
    }
    if (IS_STATIC_DEMO) {
      getSim().sendControl(payload);
      return;
    }
    if (activeWs && activeWs.readyState === WebSocket.OPEN) {
      activeWs.send(JSON.stringify({ control: payload }));
      return;
    }
    await requestJson('/api/control', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  },

  async handoffRoboData(): Promise<RoboDataHandoffResult> {
    if (IS_STATIC_DEMO) return getSim().handoffRoboData();
    return requestJson<RoboDataHandoffResult>('/api/handoff/robodata', { method: 'POST' });
  },

  async verifySimCharuco(): Promise<VirtualCharucoResult> {
    if (IS_STATIC_DEMO) return getSim().verifySimCharuco();
    return requestJson<VirtualCharucoResult>('/api/calibration/verify-sim', { method: 'POST' });
  },

  async detectLiveCharuco(): Promise<LiveCharucoDetectResult> {
    if (IS_STATIC_DEMO) return getSim().detectLiveCharuco();
    return requestJson<LiveCharucoDetectResult>('/api/calibration/detect-frame', { method: 'POST' });
  },

  subscribeTelemetry(onPacket: (pkt: TelemetryWsPacket) => void): () => void {
    if (IS_STATIC_DEMO) {
      return getSim().subscribe(onPacket);
    }
    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/telemetry`);
    activeWs = ws;
    ws.onmessage = (evt) => {
      try {
        const parsed = JSON.parse(String(evt.data)) as TelemetryWsPacket;
        if (parsed.type === 'telemetry') {
          onPacket(parsed);
        }
      } catch {
        // Ignore malformed frame
      }
    };
    const onVisibility = () => {
      if (ws.readyState === WebSocket.OPEN) {
        ws.send(JSON.stringify({ paused: document.visibilityState === 'hidden' }));
      }
    };
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      document.removeEventListener('visibilitychange', onVisibility);
      if (activeWs === ws) activeWs = null;
      ws.close();
    };
  },
};
