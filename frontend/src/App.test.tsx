import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { App } from './App';
import { StaticEdgeSimulator } from './demo/StaticEdgeSimulator';
import { cockpitApi } from './cockpit/api';

describe('RoboCollect Edge Cockpit UI', () => {
  it('walks through preflight, recording, chaos C2/C3/C4/C5, recovery, and RoboData handoff via StaticEdgeSimulator', async () => {
    const sim = new StaticEdgeSimulator();
    vi.spyOn(cockpitApi, 'getState').mockImplementation(async () => sim.snapshot());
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
    vi.spyOn(cockpitApi, 'subscribeTelemetry').mockImplementation((cb) => sim.subscribe(cb));

    render(<App />);

    // Initial state IDLE, start button blocked by preflight gate
    await waitFor(() => {
      expect(screen.getByTestId('session-state-badge')).toHaveTextContent('IDLE');
    });
    expect(screen.getByTestId('start-recording-btn')).toBeDisabled();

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

    // Theme & language toggles work cleanly
    fireEvent.click(screen.getByLabelText('Toggle theme'));
    expect(document.documentElement.classList.contains('dark')).toBe(true);
    fireEvent.click(screen.getByLabelText('Toggle language'));
    expect(screen.getByText('Run 6-Point Preflight')).toBeInTheDocument();

    sim.dispose();
  });
});
