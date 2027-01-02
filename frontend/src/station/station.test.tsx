import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import chroma from 'chroma-js';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from '../App';
import { cockpitApi } from '../cockpit/api';
import { StaticEdgeSimulator } from '../demo/StaticEdgeSimulator';
import { announceEpisodeQC, playTrafficChime, speakFeedback } from './audioFeedback';
import { CoverageHeatmapCard } from './CoverageHeatmapCard';
import {
  getHeatmapCellVisual,
  getHeatmapLegendStops,
  getTrafficLightPalette,
} from './heatmapPalette';
import { TrafficLightHero } from './TrafficLightHero';
import type { CoverageSnapshot, EpisodeQCReport, WatchSnapshot } from './types';
import { stationApi } from './watchApi';

const SAMPLE_COV: CoverageSnapshot = {
  task: 'pick_cup',
  mode: 'builtin_fk',
  grid: Array.from({ length: 8 }, (_, r) =>
    Array.from({ length: 8 }, (_, c) => (r === 3 && c === 3 ? 4 : r === 4 && c === 4 ? 1 : 0)),
  ),
  coverage_pct: 31.2,
  active_cells: 20,
  total_cells: 64,
  cold_cell: [1, 1],
  cold_zone_zh: '桌面左后角',
  cold_zone_en: 'back-left corner',
  episode_count: 5,
  conflict_episodes: [2],
};

const RED_REPORT: EpisodeQCReport = {
  episode_index: 5,
  task: 'pick_cup',
  light: 'red',
  score: 45,
  elapsed_ms: 8.4,
  headline_zh: '红灯（45分）· 相机 cam_wrist 镜头疑似大面积遮挡，建议作废重录',
  headline_en: 'RED (45) · Camera cam_wrist heavy occlusion — retry recommended',
  findings: [
    {
      rule_id: 'camera_occlusion',
      category: 'vision',
      severity: 'fail',
      summary_zh: '相机 cam_wrist 镜头疑似大面积遮挡',
      summary_en: 'Camera cam_wrist heavy occlusion',
      metrics: { occlusion_ratio: 0.6 },
    },
  ],
  coverage_delta: 0,
  conflict_with: [2],
  evaluated_at_iso: '2026-12-31T14:00:00Z',
  source_path: '/tmp/ep5',
  forced_override: false,
  override_reason: '',
};

const GREEN_REPORT: EpisodeQCReport = {
  ...RED_REPORT,
  episode_index: 6,
  light: 'green',
  score: 96,
  headline_zh: '绿灯（96分）· 覆盖率 31%，下一条建议放桌面左后角',
  headline_en: 'GREEN (96) · Coverage 31%, next: back-left corner',
  findings: [],
};

describe('StationWorkstation, WatchWorkstation, stationApi, and Audio Feedback', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('covers StationWorkstation actions, REVIEW_PENDING discard/approve, and 4-corner calibration', async () => {
    vi.spyOn(stationApi, 'getHealth').mockResolvedValue({
      status: 'ok',
      version: '0.4.1',
      ui_mode: 'station',
      state: 'REVIEW_PENDING',
      scope: 'loopback',
    });
    const sim = new StaticEdgeSimulator();
    const snap = sim.snapshot();
    snap.state = 'REVIEW_PENDING';
    snap.pending_review = RED_REPORT;
    snap.latest_qc_report = RED_REPORT;
    snap.coverage = SAMPLE_COV;
    snap.preflight = { passed: false, checked_at_iso: '', config_fingerprint: '', failed_ids: ['disk'], checks: [{ check_id: 'disk', title: 'disk', passed: false, summary: 'low', remediation: '', metrics: {} }] };

    vi.spyOn(cockpitApi, 'getState').mockResolvedValue(snap);
    vi.spyOn(cockpitApi, 'updateConfig').mockResolvedValue(snap);
    vi.spyOn(cockpitApi, 'runPreflight').mockResolvedValue(sim.runPreflight());
    vi.spyOn(cockpitApi, 'startRecording').mockResolvedValue();
    vi.spyOn(cockpitApi, 'stopRecording').mockResolvedValue();
    vi.spyOn(cockpitApi, 'discardLast').mockResolvedValue();
    vi.spyOn(cockpitApi, 'recoverQuarantine').mockResolvedValue();
    vi.spyOn(cockpitApi, 'updateChaos').mockResolvedValue();
    vi.spyOn(cockpitApi, 'killWriterNow').mockResolvedValue();
    vi.spyOn(cockpitApi, 'handoffRoboData').mockResolvedValue(sim.handoffRoboData());
    vi.spyOn(cockpitApi, 'verifySimCharuco').mockResolvedValue(sim.verifySimCharuco());
    vi.spyOn(cockpitApi, 'detectLiveCharuco').mockResolvedValue(sim.detectLiveCharuco());
    vi.spyOn(cockpitApi, 'subscribeTelemetry').mockReturnValue(() => {});
    const discardSpy = vi.spyOn(stationApi, 'discardPendingReview').mockResolvedValue();
    const approveSpy = vi.spyOn(stationApi, 'approvePendingReview').mockResolvedValue();
    const calSpy = vi.spyOn(stationApi, 'calibrateDeskCorners').mockResolvedValue();
    const resetSpy = vi.spyOn(stationApi, 'resetCoverage').mockResolvedValue();

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('station-workstation')).toBeInTheDocument();
    });
    expect(screen.queryByTestId('viewport-3d')).not.toBeInTheDocument();
    expect(screen.getByTestId('preflight-failure-banner')).toBeInTheDocument();
    expect(screen.getByTestId('traffic-light-hero')).toHaveAttribute('data-light', 'red');

    fireEvent.change(screen.getByTestId('review-override-reason'), { target: { value: 'dark_room_ok' } });
    fireEvent.click(screen.getByTestId('review-approve-btn'));
    await waitFor(() => expect(approveSpy).toHaveBeenCalledWith('dark_room_ok'));

    fireEvent.keyDown(window, { key: 'Enter' });
    await waitFor(() => expect(approveSpy).toHaveBeenCalledWith('hotkey_enter_override'));

    fireEvent.keyDown(window, { key: 'ArrowLeft' });
    await waitFor(() => expect(discardSpy).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByTestId('desk-calibrate-toggle-btn'));
    fireEvent.click(screen.getByTestId('capture-corner-back-left'));
    fireEvent.click(screen.getByTestId('capture-corner-back-right'));
    fireEvent.click(screen.getByTestId('capture-corner-front-left'));
    fireEvent.click(screen.getByTestId('capture-corner-front-right'));
    fireEvent.click(screen.getByTestId('save-desk-corners-btn'));
    await waitFor(() => expect(calSpy).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByTitle(/重置覆盖计数|Reset coverage/));
    await waitFor(() => expect(resetSpy).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByLabelText('Toggle sound'));
    fireEvent.click(screen.getByText(/语音播报|Voice/));
    fireEvent.click(screen.getByLabelText('Toggle theme'));
    fireEvent.click(screen.getByLabelText('Toggle language'));
    fireEvent.click(screen.getByTestId('chaos-c4-toggle'));
    fireEvent.click(screen.getByTestId('robodata-check-btn'));
    fireEvent.click(screen.getByTestId('open-calib-sync-btn'));
    fireEvent.click(screen.getByTestId('verify-sim-charuco-btn'));
    fireEvent.click(screen.getByTestId('detect-live-charuco-btn'));
    fireEvent.click(screen.getByLabelText('Close calibration modal'));
    sim.dispose();
  });

  it('covers WatchWorkstation read-only companion dashboard, calibration, reset, and scan', async () => {
    vi.spyOn(stationApi, 'getHealth').mockResolvedValue({
      status: 'ok',
      version: '0.4.1',
      ui_mode: 'watch',
      state: 'watching',
      scope: 'loopback',
    });
    const watchSnap: WatchSnapshot = {
      app_version: '0.4.1',
      ui_mode: 'watch',
      watch_dir: '/data/so101_run',
      state_dir: '/cache/watch/abc',
      detected_format: 'lerobot_v21',
      watcher_status: 'watching',
      read_only: true,
      counts: { green: 4, yellow: 1, red: 1 },
      latest_report: GREEN_REPORT,
      coverage: SAMPLE_COV,
      desk_bounds: null,
      preview_frames: { 'observation.images.cam_top': 'data:image/jpeg;base64,AA==' },
      ledger: [RED_REPORT, GREEN_REPORT],
    };

    vi.spyOn(stationApi, 'getWatchState').mockResolvedValue(watchSnap);
    vi.spyOn(stationApi, 'subscribeWatch').mockReturnValue(() => {});
    const pollSpy = vi
      .spyOn(stationApi, 'pollWatchNow')
      .mockResolvedValue({ evaluated: 1, state: watchSnap });
    const calSpy = vi.spyOn(stationApi, 'calibrateDeskCorners').mockResolvedValue();
    const resetSpy = vi.spyOn(stationApi, 'resetCoverage').mockResolvedValue();

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('watch-workstation')).toBeInTheDocument();
    });
    expect(screen.getByTestId('watch-readonly-badge')).toBeInTheDocument();
    expect(screen.getByTestId('watch-ledger-ep-6')).toBeInTheDocument();

    fireEvent.click(screen.getByTestId('watch-poll-btn'));
    await waitFor(() => expect(pollSpy).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByTestId('desk-calibrate-toggle-btn'));
    fireEvent.click(screen.getByTestId('save-desk-corners-btn'));
    await waitFor(() => expect(calSpy).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByTitle(/重置覆盖计数|Reset coverage/));
    await waitFor(() => expect(resetSpy).toHaveBeenCalledTimes(1));

    fireEvent.click(screen.getByLabelText('Toggle sound'));
    fireEvent.click(screen.getByText(/语音|Voice/));
    fireEvent.click(screen.getByLabelText('Toggle theme'));
    fireEvent.click(screen.getByLabelText('Toggle language'));
    expect(screen.getByText('100% Read-Only')).toBeInTheDocument();
  });

  it('exercises stationApi HTTP/WS methods and audioFeedback tones directly', async () => {
    const fetchMock = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => ({ status: 'ok', version: '0.4.1', ui_mode: 'watch', state: 'watching', scope: 'loopback' }),
    });
    vi.stubGlobal('fetch', fetchMock);

    await stationApi.getHealth();
    await stationApi.getWatchState();
    await stationApi.pollWatchNow();
    await stationApi.calibrateDeskCorners('watch', {
      front_left: [0, 1], front_right: [1, 1], back_left: [0, 0], back_right: [1, 0],
    });
    await stationApi.calibrateDeskCorners('station', {
      front_left: [0, 1], front_right: [1, 1], back_left: [0, 0], back_right: [1, 0],
    });
    await stationApi.resetCoverage('watch', 't1');
    await stationApi.resetCoverage('station');
    await stationApi.discardPendingReview();
    await stationApi.approvePendingReview('ok');
    expect(fetchMock).toHaveBeenCalledTimes(9);

    class FakeWs {
      onmessage: ((ev: { data: string }) => void) | null = null;
      close = vi.fn();
    }
    const created: FakeWs[] = [];
    vi.stubGlobal(
      'WebSocket',
      vi.fn(() => {
        const inst = new FakeWs();
        created.push(inst);
        return inst;
      }),
    );
    const onState = vi.fn();
    const unsub = stationApi.subscribeWatch(onState);
    created[0].onmessage?.({ data: JSON.stringify({ type: 'watch_state', ui_mode: 'watch' }) });
    created[0].onmessage?.({ data: 'bad-json' });
    expect(onState).toHaveBeenCalledTimes(1);
    unsub();

    const fakeOsc = { type: '', frequency: { setValueAtTime: vi.fn() }, connect: vi.fn(), start: vi.fn(), stop: vi.fn() };
    const fakeGain = { gain: { setValueAtTime: vi.fn(), exponentialRampToValueAtTime: vi.fn() }, connect: vi.fn() };
    vi.stubGlobal(
      'AudioContext',
      vi.fn(() => ({
        state: 'running',
        currentTime: 0,
        destination: {},
        createOscillator: () => fakeOsc,
        createGain: () => fakeGain,
        resume: vi.fn(),
      })),
    );
    playTrafficChime('green');
    playTrafficChime('yellow');
    playTrafficChime('red');
    speakFeedback('绿灯通过', 'zh');
    announceEpisodeQC('red', 'RED', 'en', { soundEnabled: true, voiceEnabled: true });
    expect(fakeOsc.start).toHaveBeenCalled();
  });

  it('derives chroma.js heatmap cells, NaN guards, legends, and WCAG AA traffic-light palettes', () => {
    for (const theme of ['dark', 'light'] as const) {
      const empty = getHeatmapCellVisual(0, 5, theme, false);
      const nanCell = getHeatmapCellVisual(Number.NaN, Number.NaN, theme, false);
      const cold = getHeatmapCellVisual(0, 5, theme, true);
      const mid = getHeatmapCellVisual(2, 5, theme, false);
      const peak = getHeatmapCellVisual(5, 5, theme, true);
      expect(empty.background).toMatch(/^rgba?\(/);
      expect(nanCell.background).toBe(empty.background);
      expect(cold.borderColor).not.toBe(empty.borderColor);
      expect(mid.background).toMatch(/^rgba?\(/);
      expect(peak.color).toMatch(/^#/);

      const stops = getHeatmapLegendStops(theme);
      expect(stops).toHaveLength(5);
      const canvasBg = theme === 'dark' ? '#0b0d10' : '#eef1f5';
      for (let c = 1; c <= 100; c += 1) {
        const cell = getHeatmapCellVisual(c, 100, theme, false);
        const bg = chroma(cell.background);
        const composited = chroma.mix(canvasBg, bg.alpha(1), bg.alpha(), 'rgb');
        expect(chroma.contrast(composited, cell.color)).toBeGreaterThanOrEqual(4.5);
      }

      const panelBg = theme === 'dark' ? '#111419' : '#f8f9fb';
      for (const light of ['green', 'yellow', 'red'] as const) {
        const pal = getTrafficLightPalette(light, theme);
        expect(pal.badgeBg).toMatch(/^#/);
        expect(pal.ink).toMatch(/^#/);
        expect(pal.surface).toMatch(/^rgba?\(/);
        // Badge contrast against badgeInk must meet WCAG AA (>= 4.5:1)
        expect(chroma.contrast(pal.badgeBg, pal.badgeInk)).toBeGreaterThanOrEqual(4.5);
        // Ink contrast over blended hero surface must also meet WCAG AA (>= 4.5:1)
        const surf = chroma(pal.surface);
        const blended = chroma.mix(panelBg, surf.alpha(1), surf.alpha(), 'rgb');
        expect(chroma.contrast(blended, pal.ink)).toBeGreaterThanOrEqual(4.5);
      }
    }
  });

  it('sanitizes Infinity/NaN heatmap cells and clears overrideReason after hotkey dismissal', () => {
    const weirdGrid = Array.from({ length: 8 }, () => Array<number>(8).fill(0));
    weirdGrid[0][0] = Number.POSITIVE_INFINITY;
    weirdGrid[1][1] = Number.NaN;
    render(
      <CoverageHeatmapCard
        lang="en"
        theme="dark"
        coverage={{ ...SAMPLE_COV, grid: weirdGrid, cold_cell: [1, 1] }}
        deskBounds={null}
        busy={false}
        onCalibrateCorners={() => {}}
        onResetCoverage={() => {}}
      />,
    );
    expect(screen.queryByText('Infinity')).not.toBeInTheDocument();
    expect(screen.getByText('★')).toBeInTheDocument();

    const { rerender } = render(
      <TrafficLightHero
        lang="en"
        theme="dark"
        report={RED_REPORT}
        reviewPending
        busy={false}
      />,
    );
    const input = screen.getByTestId('review-override-reason') as HTMLInputElement;
    fireEvent.change(input, { target: { value: 'stale_hotkey_note' } });
    expect(input.value).toBe('stale_hotkey_note');

    rerender(
      <TrafficLightHero
        lang="en"
        theme="dark"
        report={GREEN_REPORT}
        reviewPending={false}
        busy={false}
      />,
    );
    rerender(
      <TrafficLightHero
        lang="en"
        theme="dark"
        report={{ ...RED_REPORT, episode_index: 7 }}
        reviewPending
        busy={false}
      />,
    );
    expect((screen.getByTestId('review-override-reason') as HTMLInputElement).value).toBe('');
  });
});
