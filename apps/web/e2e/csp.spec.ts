import { expect, test, type Page } from '@playwright/test';
import { PRODUCTION_CSP } from '../csp';
import { BASE_CSV } from './charging-fixtures';
import { addRecord, safePastDate, signIn, unique } from './helpers';

// Runs the app under the production CSP (served by vite preview, copied from infra/Caddyfile) and
// fails on any securitypolicyviolation event or console message about CSP.
async function watchCsp(page: Page): Promise<string[]> {
  const found: string[] = [];
  await page.exposeFunction('__reportCsp', (m: string) => found.push(m));
  await page.addInitScript(() => {
    document.addEventListener('securitypolicyviolation', (e) => {
      void (window as unknown as { __reportCsp: (m: string) => void }).__reportCsp(
        `${e.violatedDirective} blocked ${e.blockedURI}`,
      );
    });
  });
  page.on('console', (m) => {
    if (/content security policy|refused to (load|execute|apply|connect)/i.test(m.text()))
      found.push(`console: ${m.text()}`);
  });
  page.on('pageerror', (e) => {
    if (/content security policy/i.test(e.message)) found.push(`pageerror: ${e.message}`);
  });
  return found;
}

test('the page is served with the production CSP header', async ({ page }) => {
  const res = await page.goto('/');
  expect(res?.headers()['content-security-policy']).toBe(PRODUCTION_CSP);
  expect(res?.headers()['x-content-type-options']).toBe('nosniff');
});

test('using the whole app raises no CSP violation', async ({ page }) => {
  const violations = await watchCsp(page);
  await page.goto('/');
  await signIn(page);
  await page.getByRole('link', { name: 'Vehicle' }).click();
  await expect(page.getByRole('heading', { name: 'Vehicle' })).toBeVisible();
  const description = unique('CSP');
  await page.getByRole('link', { name: 'Maintenance' }).click();
  const intervals = page.getByTestId('service-intervals');
  await intervals.getByText(/^Service intervals: every 40,000 km/).click();
  await expect(intervals.getByTestId('intervals-source')).toContainText('retrieved 2026-11-16');
  await addRecord(page, { description, date: safePastDate() });
  await page.getByRole('link', { name: new RegExp(description) }).click();
  await page.getByRole('link', { name: 'Edit' }).click();
  await page.getByLabel('Notes').fill('<img src=x onerror=alert(1)>');
  await page.getByRole('button', { name: 'Save changes' }).click();
  await expect(page.getByText('<img src=x onerror=alert(1)>')).toBeVisible();
  await page.getByRole('button', { name: 'Delete' }).click();
  await page.getByRole('alertdialog').getByRole('button', { name: 'Delete' }).click();
  await expect(page.getByRole('heading', { name: 'Service history' })).toBeVisible();
  await page.getByRole('button', { name: 'Sync now' }).click();

  // Home charging (FR-13): reading a file in the browser, the import, a rate, and the deletes.
  await page.getByRole('link', { name: 'Energy', exact: true }).click();
  const homeCharging = page.getByRole('navigation', { name: 'Home charging pages' });
  await page
    .getByRole('region', { name: 'Home charging' })
    .getByRole('link', { name: 'Import', exact: true })
    .click();
  await page.getByLabel('ChargerSync CSV file').setInputFiles({
    name: 'export.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(BASE_CSV, 'utf-8'),
  });
  await page.getByRole('button', { name: 'Import 4 new sessions' }).click();
  await expect(page.getByTestId('import-result')).toContainText('Created: 4');
  await homeCharging.getByRole('link', { name: 'Rate' }).click();
  await page.getByLabel('Rate (sen per kWh)').fill('31.5');
  await page.getByLabel('Effective from').fill('2026-01-01');
  await page.getByRole('button', { name: 'Save rate' }).click();
  await expect(page.getByTestId('rate-notice')).toHaveText('Rate saved.');
  await homeCharging.getByRole('link', { name: 'Sessions' }).click();
  await expect(page.getByTestId('month-summary')).toHaveCount(2);
  await page.getByRole('button', { name: 'Delete all sessions' }).click();
  await page.getByRole('alertdialog').getByRole('button', { name: 'Yes, delete all' }).click();
  await expect(page.getByText('No home charging sessions yet.')).toBeVisible();
  await homeCharging.getByRole('link', { name: 'Rate' }).click();
  await page.getByRole('button', { name: /^Delete the rate from/ }).click();
  await page.getByRole('alertdialog').getByRole('button', { name: 'Yes, delete' }).click();
  await expect(page.getByTestId('rate-notice')).toHaveText('Rate deleted.');

  await page.reload(); // the service worker registers and serves the shell
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  expect(violations).toEqual([]);
});

test('the detector itself works: an inline script is blocked and reported', async ({ page }) => {
  const violations = await watchCsp(page);
  await page.goto('/');
  await page.evaluate(() => {
    const s = document.createElement('script');
    s.textContent = 'window.__ran = 1';
    document.body.appendChild(s);
  });
  await expect.poll(() => violations.length).toBeGreaterThan(0);
  expect(
    await page.evaluate(() => (window as unknown as { __ran?: number }).__ran),
  ).toBeUndefined();
});
