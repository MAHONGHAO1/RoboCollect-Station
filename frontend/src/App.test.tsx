import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { App } from './App';
import { cockpitApi } from './cockpit/api';
import { StaticEdgeSimulator } from './demo/StaticEdgeSimulator';
import { stationApi } from './station/watchApi';

describe('RoboCollect Edge Cockpit UI', () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('walks through preflight, recording, teleop, chaos C1-C6, recovery, and RoboData handoff', async () => {
    vi.spyOn(stationApi, 'getHealth').mockResolvedValue({
      status: 'ok',
      version: '0.4.1',
      ui_mode: 'demo',
      state: 'IDLE',
      scope: 'loopback',
    });
    const sim = new StaticEdgeSimulator();
    vi.spyOn(cockpitApi, 'getState').mockImplementation(async () => sim.snapshot());
    const cfgSpy = vi.spyOn(cockpitApi, 'updateConfig').mockImplementation(async (patch) => {
      return sim.configure(patch);
    });
    const ctrlSpy = vi.spyOn(cockpitApi, 'sendControl').mockImplementation(async () => {});
    vi.spyOn(cockpitApi, 'runPreflight').mockImplementation(async () => sim.runPreflight());
    vi.spyOn(cockpitApi, 'startRecording').mockImplementation(async (t) => sim.startRecording(t));
    vi.spyOn(cockpitApi, 'stopRecording').mockImplementation(async () => sim.stopRecording());
    vi.spyOn(cockpitApi, 'updateChaos').mockImplementation(async (p) => {
      sim.updateChaos(p);
    });
    vi.spyOn(cockpitApi, 'killWriterNow').mockImplementation(async () => sim.killWriterNow());
    vi.spyOn(cockpitApi, 'recoverQuarantine').mockImplementation(async () => sim.recover());
    vi.spyOn(cockpitApi, 'discardLast').mockImplementation(async () => sim.discardLast());
    vi.spyOn(cockpitApi, 'handoffRoboData').mockImplementation(async () => sim.handoffRoboData());
    vi.spyOn(cockpitApi, 'verifySimCharuco').mockImplementation(async () => sim.verifySimCharuco());
    vi.spyOn(cockpitApi, 'detectLiveCharuco').mockImplementation(async () => sim.detectLiveCharuco());
    vi.spyOn(cockpitApi, 'subscribeTelemetry').mockImplementation((cb) => sim.subscribe(cb));

    render(<App />);

    await waitFor(() => {
      expect(screen.getByTestId('session-state-badge')).toHaveTextContent('IDLE');
    });
    expect(screen.getByTestId('start-recording-btn')).toBeDisabled();

    // Adapter selection & task prompt editing
    fireEvent.change(screen.getByTestId('adapter-select'), { target: { value: 'synthetic' } });
    await waitFor(() => expect(cfgSpy).toHaveBeenCalledWith({ adapter_id: 'synthetic' }));

    fireEvent.change(screen.getByLabelText(/Task Prompt|当前录制任务描述/), {
      target: { value: 'grasp_blue_block' },
    });

    // Interactive teleop: all 4 nudge buttons + global WASD/Arrow shortcuts
    fireEvent.click(screen.getByLabelText('Nudge Up'));
    fireEvent.click(screen.getByLabelText('Nudge Down'));
    fireEvent.click(screen.getByLabelText('Nudge Left'));
    fireEvent.click(screen.getByLabelText('Nudge Right'));
    fireEvent.keyDown(window, { key: 'w' });
    fireEvent.keyDown(window, { key: 'a' });
    fireEvent.keyDown(window, { key: 's' });
    fireEvent.keyDown(window, { key: 'd' });
    fireEvent.keyDown(window, { key: 'ArrowUp' });
    expect(ctrlSpy).toHaveBeenCalledWith(0, 1);
    expect(ctrlSpy).toHaveBeenCalledWith(-1, 0);

    // C1 + C2 toggles
    fireEvent.click(screen.getByTestId('chaos-c1-toggle'));
    fireEvent.click(screen.getByTestId('chaos-c2-toggle'));
    await waitFor(() => {
      expect(screen.getByTestId('chaos-c1-toggle')).toBeChecked();
      expect(screen.getByTestId('chaos-c2-toggle')).toBeChecked();
    });
    fireEvent.click(screen.getByTestId('chaos-c1-toggle'));
    fireEvent.click(screen.getByTestId('chaos-c2-toggle'));

    // C4: Block preflight with low-disk injection
    fireEvent.click(screen.getByTestId('chaos-c4-toggle'));
    await waitFor(() => {
      expect(screen.getByTestId('chaos-c4-toggle')).toBeChecked();
      expect(screen.getByTestId('run-preflight-btn')).not.toBeDisabled();
    });
    fireEvent.click(screen.getByTestId('run-preflight-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('preflight-failure-banner')).toBeInTheDocument();
    });

    // Clear C4 -> Run preflight -> ARMED
    fireEvent.click(screen.getByTestId('chaos-c4-toggle'));
    await waitFor(() => {
      expect(screen.getByTestId('chaos-c4-toggle')).not.toBeChecked();
      expect(screen.getByTestId('run-preflight-btn')).not.toBeDisabled();
    });
    fireEvent.click(screen.getByTestId('run-preflight-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('session-state-badge')).toHaveTextContent('ARMED');
    });

    // Record episode 0 cleanly
    fireEvent.click(screen.getByTestId('start-recording-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('stop-recording-btn')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByTestId('stop-recording-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('episode-row-0')).toBeInTheDocument();
    });

    // RoboData check on clean episode -> Passed
    fireEvent.click(screen.getByTestId('robodata-check-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('robodata-handoff-result')).toHaveTextContent('0');
    });

    // C5: Record bad episode -> RoboData flags timestamp_interval
    fireEvent.click(screen.getByTestId('chaos-c5-toggle'));
    await waitFor(() => {
      expect(screen.getByTestId('chaos-c5-toggle')).toBeChecked();
      expect(screen.getByTestId('start-recording-btn')).not.toBeDisabled();
    });
    fireEvent.click(screen.getByTestId('start-recording-btn'));
    await waitFor(() => expect(screen.getByTestId('stop-recording-btn')).toBeInTheDocument());
    fireEvent.click(screen.getByTestId('stop-recording-btn'));
    await waitFor(() => expect(screen.getByTestId('episode-row-1')).toBeInTheDocument());

    fireEvent.click(screen.getByTestId('robodata-check-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('robodata-handoff-result')).toHaveTextContent('timestamp_interval');
    });

    // C6: Discard last episode
    fireEvent.click(screen.getByTestId('discard-last-btn'));
    await waitFor(() => {
      expect(screen.queryByTestId('episode-row-1')).not.toBeInTheDocument();
    });

    // C3: Hard-kill writer subprocess -> QUARANTINED -> Recover -> IDLE
    fireEvent.click(screen.getByTestId('start-recording-btn'));
    await waitFor(() => expect(screen.getByTestId('chaos-c3-kill-btn')).not.toBeDisabled());
    fireEvent.click(screen.getByTestId('chaos-c3-kill-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('session-state-badge')).toHaveTextContent('QUARANTINED');
    });
    fireEvent.click(screen.getByTestId('recover-quarantine-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('session-state-badge')).toHaveTextContent('IDLE');
    });

    // Default theme is dark; clicking Toggle theme switches to light
    expect(document.documentElement.classList.contains('dark')).toBe(true);
    fireEvent.click(screen.getByLabelText('Toggle theme'));
    expect(document.documentElement.classList.contains('light')).toBe(true);
    fireEvent.click(screen.getByLabelText('Toggle language'));
    expect(screen.getByText('Run 8-Point Preflight')).toBeInTheDocument();

    // Calibration & Time Sync modal: verify virtual ChArUco AX=XB, live detect, strict gate toggle
    fireEvent.click(screen.getByTestId('open-calib-sync-btn'));
    expect(screen.getByTestId('calibration-sync-modal')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('verify-sim-charuco-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('verify-sim-result')).toHaveTextContent('PASSED');
    });
    fireEvent.click(screen.getByTestId('detect-live-charuco-btn'));
    await waitFor(() => {
      expect(screen.getByTestId('detect-live-result')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByTestId('strict-calib-sync-toggle'));
    await waitFor(() => expect(cfgSpy).toHaveBeenCalledWith({ strict_calib_sync: true }));
    fireEvent.click(screen.getByLabelText('Close calibration modal'));

    // 3D viewport, camera frustum toggle & IK teleop mode switch
    expect(screen.getByTestId('viewport-3d')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('toggle-frustums-btn'));
    fireEvent.click(screen.getByTestId('toggle-teleop-mode-btn'));
    fireEvent.keyDown(window, { key: 'e' });
    fireEvent.keyDown(window, { key: 'q' });

    sim.dispose();
  });

  it('switches MuJoCo environment via sim-env-select when env_options are present', async () => {
    vi.spyOn(stationApi, 'getHealth').mockResolvedValue({
      status: 'ok',
      version: '0.4.1',
      ui_mode: 'demo',
      state: 'IDLE',
      scope: 'loopback',
    });
    const sim = new StaticEdgeSimulator();
    const base = sim.snapshot();
    base.adapter = {
      ...base.adapter,
      adapter_id: 'gymnasium_sim',
      label: 'Gymnasium MuJoCo (Reacher-v5)',
      env_options: ['Reacher-v5', 'Pusher-v5'],
      active_env: 'Reacher-v5',
    };
    vi.spyOn(cockpitApi, 'getState').mockResolvedValue(base);
    const cfgSpy = vi.spyOn(cockpitApi, 'updateConfig').mockResolvedValue(base);
    vi.spyOn(cockpitApi, 'subscribeTelemetry').mockReturnValue(() => {});

    render(<App />);
    const envSelect = await screen.findByTestId('sim-env-select');
    fireEvent.change(envSelect, { target: { value: 'Pusher-v5' } });
    await waitFor(() => expect(cfgSpy).toHaveBeenCalledWith({ env_id: 'Pusher-v5' }));
    sim.dispose();
  });
});
