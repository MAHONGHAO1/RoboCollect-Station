import { expect, test } from '@playwright/test';

test('zero-mock live FastAPI cockpit end-to-end flow', async ({ page }) => {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });
  page.on('pageerror', (err) => pageErrors.push(String(err)));

  await page.setViewportSize({ width: 1440, height: 920 });
  await page.goto('/');
  await expect(page.getByTestId('station-workstation')).toBeVisible({ timeout: 10_000 });
  await expect(page.getByTestId('viewport-3d')).toHaveCount(0);
  await expect(page.getByTestId('traffic-light-hero')).toBeVisible();
  await expect(page.getByTestId('coverage-heatmap-card')).toBeVisible();
  await expect(page.getByTestId('session-state-badge')).toHaveText('IDLE');
  await expect(page.getByTestId('start-recording-btn')).toBeDisabled();

  // 1) C4 hard-block preflight -> clear -> pass preflight -> ARMED
  await page.getByTestId('chaos-c4-toggle').click();
  await expect(page.getByTestId('chaos-c4-toggle')).toBeChecked();
  await page.getByTestId('run-preflight-btn').click();
  await expect(page.getByTestId('preflight-failure-banner')).toBeVisible({ timeout: 10_000 });
  await expect(page.getByTestId('start-recording-btn')).toBeDisabled();

  await page.getByTestId('chaos-c4-toggle').click();
  await expect(page.getByTestId('chaos-c4-toggle')).not.toBeChecked();
  await page.getByTestId('run-preflight-btn').click();
  await expect(page.getByTestId('session-state-badge')).toHaveText('ARMED', { timeout: 10_000 });

  // 2) Record clean episode 0 with keyboard teleop -> commit
  await page.getByTestId('start-recording-btn').click();
  await expect(page.getByTestId('stop-recording-btn')).toBeVisible({ timeout: 10_000 });
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('w');
  await page.waitForTimeout(1000);
  await page.getByTestId('stop-recording-btn').click();
  await expect(page.getByTestId('episode-row-0')).toBeVisible({ timeout: 15_000 });

  // 3) Live RoboData handoff on clean episode
  await page.getByTestId('robodata-check-btn').click();
  await expect(page.getByTestId('robodata-handoff-result')).toBeVisible({ timeout: 20_000 });

  // 4) C5 bad episode -> C6 discard last
  await page.getByTestId('chaos-c5-toggle').click();
  await expect(page.getByTestId('chaos-c5-toggle')).toBeChecked();
  await page.getByTestId('start-recording-btn').click();
  await expect(page.getByTestId('stop-recording-btn')).toBeVisible({ timeout: 10_000 });
  await page.waitForTimeout(1000);
  await page.getByTestId('stop-recording-btn').click();
  await expect(page.getByTestId('episode-row-1')).toBeVisible({ timeout: 15_000 });

  await page.getByTestId('robodata-check-btn').click();
  await expect(page.getByTestId('robodata-handoff-result')).toBeVisible({ timeout: 20_000 });
  await page.getByTestId('chaos-c5-toggle').click();

  await page.getByTestId('discard-last-btn').click();
  await expect(page.getByTestId('episode-row-1')).toHaveCount(0, { timeout: 10_000 });

  // 5) Theme + English toggle + Calibration & Sync modal verification
  await page.getByLabel('Toggle theme').click();
  await page.getByLabel('Toggle language').click();
  await expect(page.getByText('Preflight 8/8 OK')).toBeVisible();
  await page.getByTestId('open-calib-sync-btn').click();
  await expect(page.getByTestId('calibration-sync-modal')).toBeVisible();
  await page.getByTestId('verify-sim-charuco-btn').click();
  await expect(page.getByTestId('verify-sim-result')).toContainText('PASSED', { timeout: 15_000 });
  await page.getByLabel('Close calibration modal').click();
  if (process.env.ROBOCOLLECT_E2E_DARK_SHOT) {
    await page.waitForTimeout(300);
    await page.screenshot({ path: process.env.ROBOCOLLECT_E2E_DARK_SHOT, fullPage: false });
  }
  await page.getByLabel('Toggle theme').click();
  await page.getByLabel('Toggle language').click();

  // 6) Live C3 SIGKILL on real writer subprocess -> QUARANTINED -> Recover -> IDLE
  await page.getByTestId('start-recording-btn').click();
  await expect(page.getByTestId('chaos-c3-kill-btn')).toBeEnabled({ timeout: 10_000 });
  await page.waitForTimeout(400);
  await page.getByTestId('chaos-c3-kill-btn').click();
  await expect(page.getByTestId('session-state-badge')).toHaveText('QUARANTINED', { timeout: 10_000 });
  await page.getByTestId('recover-quarantine-btn').click();
  await expect(page.getByTestId('session-state-badge')).toHaveText('IDLE', { timeout: 10_000 });

  await expect(page.getByTestId('episode-row-0')).toBeVisible();
  expect(consoleErrors).toEqual([]);
  expect(pageErrors).toEqual([]);
});

test('live Gymnasium MuJoCo physics recording and env switch when [sim] is available', async ({
  page,
}) => {
  const res = await page.request.get('/api/adapters');
  const adapters = (await res.json()) as Array<{ adapter_id: string; available: boolean }>;
  const sim = adapters.find((a) => a.adapter_id === 'gymnasium_sim');
  test.skip(!sim?.available, 'Optional [sim] extra not installed in this environment');

  const consoleErrors: string[] = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });

  await page.setViewportSize({ width: 1440, height: 920 });
  const stateResp = await page.request.get('/api/state');
  const currentState = (await stateResp.json()) as { output_dir: string };
  await page.request.post('/api/config', {
    data: { output_dir: `${currentState.output_dir}/mujoco_e2e_session` },
  });

  await page.goto('/');
  await page.getByTestId('adapter-select').selectOption('gymnasium_sim');
  await expect(page.getByTestId('sim-env-select')).toBeVisible({ timeout: 10_000 });
  await expect(page.getByTestId('session-state-badge')).toHaveText('IDLE');

  // Preflight -> ARMED on Reacher-v5
  await page.getByTestId('run-preflight-btn').click();
  await expect(page.getByTestId('session-state-badge')).toHaveText('ARMED', { timeout: 15_000 });

  // Record real MuJoCo episode with keyboard teleop
  await page.getByTestId('start-recording-btn').click();
  await expect(page.getByTestId('stop-recording-btn')).toBeVisible({ timeout: 10_000 });
  await page.keyboard.press('d');
  await page.keyboard.press('w');
  await page.waitForTimeout(1200);
  await page.getByTestId('stop-recording-btn').click();
  await expect(page.getByTestId('episode-row-0')).toBeVisible({ timeout: 15_000 });

  // Run live RoboData QC against the homogeneous MuJoCo dataset
  await page.getByTestId('robodata-check-btn').click();
  await expect(page.getByTestId('robodata-handoff-result')).toContainText('0', { timeout: 25_000 });

  if (process.env.ROBOCOLLECT_E2E_MUJOCO_SHOT) {
    await page.waitForTimeout(400);
    await page.screenshot({ path: process.env.ROBOCOLLECT_E2E_MUJOCO_SHOT, fullPage: false });
  }

  // Switch MuJoCo environment Reacher-v5 -> Pusher-v5 (must invalidate preflight to IDLE)
  await page.getByTestId('sim-env-select').selectOption('Pusher-v5');
  await expect(page.getByTestId('session-state-badge')).toHaveText('IDLE', { timeout: 10_000 });
  await page.getByTestId('run-preflight-btn').click();
  await expect(page.getByTestId('session-state-badge')).toHaveText('ARMED', { timeout: 15_000 });
  expect(consoleErrors).toEqual([]);
});

test('static GitHub Pages demo bundle full walkthrough when ROBOCOLLECT_PAGES_URL is set', async ({
  page,
}) => {
  const pagesUrl = process.env.ROBOCOLLECT_PAGES_URL;
  test.skip(!pagesUrl, 'ROBOCOLLECT_PAGES_URL not set');

  const consoleErrors: string[] = [];
  const failedRequests: string[] = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });
  page.on('requestfailed', (req) => failedRequests.push(`${req.url()} (${req.failure()?.errorText})`));

  await page.setViewportSize({ width: 1440, height: 920 });
  await page.goto(pagesUrl!);
  await expect(page.getByText(/3D 沙盒|3D SANDBOX/)).toBeVisible();
  await page.getByTestId('run-preflight-btn').click();
  await expect(page.getByTestId('session-state-badge')).toHaveText('ARMED');

  await page.getByTestId('start-recording-btn').click();
  await page.waitForTimeout(900);
  await page.getByTestId('stop-recording-btn').click();
  await expect(page.getByTestId('episode-row-0')).toBeVisible();
  await page.getByTestId('robodata-check-btn').click();
  await expect(page.getByTestId('robodata-handoff-result')).toContainText('0');

  if (process.env.ROBOCOLLECT_E2E_PAGES_SHOT) {
    await page.waitForTimeout(300);
    await page.screenshot({ path: process.env.ROBOCOLLECT_E2E_PAGES_SHOT, fullPage: false });
  }

  // C3 kill & recover in static sandbox
  await page.getByTestId('start-recording-btn').click();
  await page.getByTestId('chaos-c3-kill-btn').click();
  await expect(page.getByTestId('session-state-badge')).toHaveText('QUARANTINED');
  await page.getByTestId('recover-quarantine-btn').click();
  await expect(page.getByTestId('session-state-badge')).toHaveText('IDLE');

  expect(consoleErrors).toEqual([]);
  expect(failedRequests).toEqual([]);
});
