import { afterEach, describe, expect, it, vi } from 'vitest';
import { cockpitApi } from './api';

describe('cockpitApi HTTP & WebSocket transport', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('invokes REST endpoints cleanly and propagates HTTP error detail', async () => {
    const fetchMock = vi.fn().mockImplementation(async (url: string) => {
      if (url === '/api/recording/start') {
        return {
          ok: false,
          status: 409,
          json: async () => ({ detail: 'Run preflight first' }),
        };
      }
      return {
        ok: true,
        status: 200,
        json: async () => ({ ok: true, state: 'IDLE' }),
      };
    });
    vi.stubGlobal('fetch', fetchMock);

    await cockpitApi.getState();
    await cockpitApi.updateConfig({ adapter_id: 'synthetic', fps: 30, task_prompt: 't1' });
    await cockpitApi.runPreflight();
    await expect(cockpitApi.startRecording('t1')).rejects.toThrow('Run preflight first');
    await cockpitApi.stopRecording();
    await cockpitApi.discardLast();
    await cockpitApi.recoverQuarantine();
    await cockpitApi.updateChaos({ c2_slow_disk_ms: 50 });
    await cockpitApi.killWriterNow();
    await cockpitApi.sendControl(0.2, -0.1);
    await cockpitApi.handoffRoboData();

    expect(fetchMock).toHaveBeenCalledTimes(11);
  });

  it('subscribes to telemetry WebSocket and pauses when tab hides', () => {
    const sent: string[] = [];
    let closed = false;
    const handlers: Array<(e: { data: string }) => void> = [];

    class FakeWebSocket {
      static OPEN = 1;
      readyState = 1;
      set onmessage(fn: (e: { data: string }) => void) {
        handlers.push(fn);
      }
      send(data: string) {
        sent.push(data);
      }
      close() {
        closed = true;
      }
    }
    vi.stubGlobal('WebSocket', FakeWebSocket);

    const received: unknown[] = [];
    const unsub = cockpitApi.subscribeTelemetry((pkt) => received.push(pkt));
    handlers.forEach((h) => h({ data: JSON.stringify({ type: 'telemetry', state: 'RECORDING' }) }));
    handlers.forEach((h) => h({ data: 'not-json' }));
    expect(received).toHaveLength(1);

    Object.defineProperty(document, 'visibilityState', { value: 'hidden', configurable: true });
    document.dispatchEvent(new Event('visibilitychange'));
    expect(sent).toContain(JSON.stringify({ paused: true }));

    unsub();
    expect(closed).toBe(true);
  });
});
