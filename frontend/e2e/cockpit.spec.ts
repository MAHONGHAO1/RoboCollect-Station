import { expect, test } from '@playwright/test';

test('zero-mock live FastAPI cockpit end-to-end flow', async ({ page }) => {
  const consoleErrors: string[] = [];
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text());
  });

  await page.goto('/');
  await expect(page.getByTestId('session-state-badge')).toHaveText('IDLE');
  await expect(page.getByTestId('start-recording-btn')).toBeDisabled();

  // 1) Run real 6-point preflight -> ARMED
  await page.getByTestId('run-preflight-btn').click();
  await expect(page.getByTestId('session-state-badge')).toHaveText('ARMED', { timeout: 10_000 });

  // 2) Record real episode 0 in isolated writer subprocess -> commit
  await page.getByTestId('start-recording-btn').click();
  await expect(page.getByTestId('stop-recording-btn')).toBeVisible({ timeout: 10_000 });
  await page.waitForTimeout(1000);
  await page.getByTestId('stop-recording-btn').click();
  await expect(page.getByTestId('episode-row-0')).toBeVisible({ timeout: 15_000 });

  if (process.env.ROBOCOLLECT_E2E_SCREENSHOT) {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.waitForTimeout(300);
    await page.screenshot({ path: process.env.ROBOCOLLECT_E2E_SCREENSHOT, fullPage: false });
  }

  // 3) Run live C3 SIGKILL on real writer subprocess -> QUARANTINED -> Recover -> IDLE
  await page.getByTestId('start-recording-btn').click();
  await expect(page.getByTestId('chaos-c3-kill-btn')).toBeEnabled({ timeout: 10_000 });
  await page.waitForTimeout(400);
  await page.getByTestId('chaos-c3-kill-btn').click();
  await expect(page.getByTestId('session-state-badge')).toHaveText('QUARANTINED', { timeout: 10_000 });
  await page.getByTestId('recover-quarantine-btn').click();
  await expect(page.getByTestId('session-state-badge')).toHaveText('IDLE', { timeout: 10_000 });

  // Original committed episode 0 must remain 100% intact
  await expect(page.getByTestId('episode-row-0')).toBeVisible();
  expect(consoleErrors).toEqual([]);
});
