import { expect, test, type APIRequestContext, type Locator, type Page } from '@playwright/test';
import {
  BASE,
  BASE_CSV,
  S1,
  S2,
  S3,
  S4,
  S5,
  SERIAL_A,
  SERIAL_B,
  csv,
  row,
  type Session,
} from './charging-fixtures';
import { PASSWORD, USERNAME, klDate, signIn } from './helpers';

// Home charging (FR-13, AC-109 to AC-124): the Import, Sessions and Rate pages against the real API.
// The sessions and rates are made up (see charging-fixtures.ts). Every test starts from an empty
// charging state, which it sets through the API, so the tests do not depend on each other.

interface StoredSession {
  id: string;
  started_at: string;
  ended_at: string;
  energy_wh: number;
  charger_label: string;
}
interface StoredRate {
  id: string;
  effective_from: string;
  rate_centisen_per_kwh: number;
}

/** The API as a second profile sees it: its own sign-in, nothing shared with the page under test. */
async function apiFor(request: APIRequestContext) {
  const tok = await request.post('/api/v1/auth/token', {
    data: { username: USERNAME, password: PASSWORD },
  });
  expect(tok.status()).toBe(200);
  const { access_token } = (await tok.json()) as { access_token: string };
  const headers = { Authorization: `Bearer ${access_token}` };
  const get = async <T>(path: string): Promise<T> => {
    const res = await request.get(path, { headers });
    expect(res.status(), path).toBe(200);
    return (await res.json()) as T;
  };
  const api = {
    headers,
    sessions: async () =>
      (await get<{ items: StoredSession[] }>('/api/v1/charge-sessions?limit=100')).items,
    rates: async () => (await get<{ items: StoredRate[] }>('/api/v1/charging-rates')).items,
    expenseIds: async () =>
      (await get<{ items: { id: string }[] }>('/api/v1/expenses?limit=100')).items.map((e) => e.id),
    async seedSessions(rows: readonly Session[], label = 'Home') {
      const res = await request.post('/api/v1/charge-sessions/import', {
        headers,
        data: {
          charger_label: label,
          sessions: rows.map((s) => ({
            started_at: s.startUtc,
            ended_at: s.endUtc,
            energy_wh: s.wh,
          })),
        },
      });
      expect(res.ok(), 'seed sessions').toBe(true);
    },
    async addRate(effectiveFrom: string, centisen: number) {
      const res = await request.post('/api/v1/charging-rates', {
        headers,
        data: {
          id: crypto.randomUUID(),
          effective_from: effectiveFrom,
          rate_centisen_per_kwh: centisen,
        },
      });
      expect(res.ok(), 'add rate').toBe(true);
    },
    async reset() {
      const del = await request.delete('/api/v1/charge-sessions?confirm=delete_all', { headers });
      expect(del.ok(), 'delete all sessions').toBe(true);
      for (const r of await api.rates()) {
        const res = await request.delete(`/api/v1/charging-rates/${r.id}`, { headers });
        expect(res.ok(), 'delete rate').toBe(true);
      }
    },
  };
  return api;
}

interface Seen {
  method: string;
  url: string;
  body: string;
}
/** Every request the page makes from now on. */
function watchRequests(page: Page): Seen[] {
  const seen: Seen[] = [];
  page.on('request', (r) => {
    seen.push({ method: r.method(), url: r.url(), body: r.postData() ?? '' });
  });
  return seen;
}
const importPosts = (seen: Seen[]) =>
  seen.filter(
    (r) => r.method === 'POST' && new URL(r.url).pathname === '/api/v1/charge-sessions/import',
  );

const tab = (page: Page, name: string) =>
  page.getByRole('navigation', { name: 'Main', exact: true }).getByRole('link', { name });
const homeNav = (page: Page) => page.getByRole('navigation', { name: 'Home charging pages' });

async function openCharging(page: Page, which: 'Sessions' | 'Import' | 'Rate'): Promise<void> {
  await tab(page, 'Energy').click();
  await page
    .getByRole('region', { name: 'Home charging' })
    .getByRole('link', { name: which, exact: true })
    .click();
}

async function chooseCsv(page: Page, text: string): Promise<void> {
  await page.getByLabel('ChargerSync CSV file').setInputFiles({
    name: 'export.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(text, 'utf-8'),
  });
}

/** The figure beside a name in a month card ("Sessions", "Energy at the wall", ...). */
const figure = (card: Locator, name: string) => card.locator(`dt:text-is("${name}") + dd`);
const month = (page: Page, label: string) =>
  page.getByTestId('month-summary').filter({ has: page.getByRole('heading', { name: label }) });

const stored = (s: Session) => ({
  started: new Date(s.startUtc).toISOString(),
  ended: new Date(s.endUtc).toISOString(),
  wh: s.wh,
});
const storedOf = (rows: StoredSession[]) =>
  rows.map((r) => ({
    started: new Date(r.started_at).toISOString(),
    ended: new Date(r.ended_at).toISOString(),
    wh: r.energy_wh,
  }));

test('AC-123: the Energy tab leads to the three pages and the tab bar keeps its six tabs', async ({
  page,
}) => {
  await page.goto('/');
  await signIn(page);
  const links = page.getByRole('navigation', { name: 'Main', exact: true }).getByRole('link');
  await expect(links).toHaveCount(6);

  await tab(page, 'Energy').click();
  const card = page.getByRole('region', { name: 'Home charging' });
  await card.getByRole('link', { name: 'Sessions', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Home charging', level: 1 })).toBeVisible();
  await expect(homeNav(page).getByRole('link', { name: 'Sessions' })).toHaveAttribute(
    'aria-current',
    'page',
  );
  await homeNav(page).getByRole('link', { name: 'Import' }).click();
  await expect(page.getByRole('heading', { name: 'Import charging sessions' })).toBeVisible();
  await expect(homeNav(page).getByRole('link', { name: 'Import' })).toHaveAttribute(
    'aria-current',
    'page',
  );
  await homeNav(page).getByRole('link', { name: 'Rate' }).click();
  await expect(page.getByRole('heading', { name: 'Charging rate' })).toBeVisible();
  await expect(homeNav(page).getByRole('link', { name: 'Rate' })).toHaveAttribute(
    'aria-current',
    'page',
  );
  await expect(links).toHaveCount(6);
});

test('AC-109: every charging endpoint refuses a request without a token and answers no-store', async ({
  request,
}) => {
  const id = crypto.randomUUID();
  const calls = [
    ['GET', '/api/v1/charge-sessions'],
    ['GET', '/api/v1/charge-sessions/summary'],
    ['POST', '/api/v1/charge-sessions/import'],
    ['DELETE', `/api/v1/charge-sessions/${id}`],
    ['DELETE', '/api/v1/charge-sessions?confirm=delete_all'],
    ['GET', '/api/v1/charging-rates'],
    ['POST', '/api/v1/charging-rates'],
    ['DELETE', `/api/v1/charging-rates/${id}`],
  ] as const;
  for (const [method, path] of calls) {
    const res = await request.fetch(path, { method });
    expect(res.status(), `${method} ${path} without a token`).toBe(401);
  }

  const api = await apiFor(request);
  for (const path of [
    '/api/v1/charge-sessions',
    '/api/v1/charge-sessions/summary',
    '/api/v1/charging-rates',
  ]) {
    const res = await request.get(path, { headers: api.headers });
    expect(res.status()).toBe(200);
    expect(res.headers()['cache-control'], path).toContain('no-store');
  }
});

test('AC-110/111/112: a wrong header is refused, a file previews its rows and rejects, cancel saves nothing', async ({
  page,
  request,
}) => {
  const api = await apiFor(request);
  await api.reset();
  const seen = watchRequests(page);
  await page.goto('/');
  await signIn(page);
  await openCharging(page, 'Import');

  // AC-111: any header but the six names, in order, refuses the file and shows no rows.
  await chooseCsv(page, 'Name,When\r\nsomebody,yesterday\r\n');
  await expect(page.getByTestId('import-refused')).toContainText(
    'This is not a ChargerSync export.',
  );
  await expect(page.getByTestId('import-preview')).toHaveCount(0);

  // AC-110/112: the preview counts new and rejected rows, with the spreadsheet row and the reason.
  await chooseCsv(page, BASE_CSV);
  await expect(page.getByTestId('import-refused')).toHaveCount(0);
  await expect(page.getByTestId('count-new')).toHaveText('New: 4');
  await expect(page.getByTestId('count-imported')).toHaveText('Already imported: 0');
  await expect(page.getByTestId('count-rejected')).toHaveText('Rejected: 3');
  await expect(page.getByTestId('rejected-row')).toHaveText([
    'Row 6: Start Time not understood',
    'Row 7: Energy not understood',
    'Row 8: Duration does not match',
  ]);
  // Times are read day first and as Kuala Lumpur time: row 5 is 1 November, not 31 October.
  const samples = page.getByTestId('sample-row');
  await expect(samples).toHaveCount(4);
  await expect(samples.nth(0)).toHaveText(
    /^Row 2: 5 Oct 2026,? 20:00 \(KL\) to 5 Oct 2026,? 22:30 \(KL\), 10\.000 kWh \(new\)$/,
  );
  await expect(samples.nth(3)).toHaveText(
    /^Row 5: 1 Nov 2026,? 01:00 \(KL\) to 1 Nov 2026,? 03:00 \(KL\), 12\.000 kWh \(new\)$/,
  );
  await expect(page.getByTestId('import-charger')).toHaveText('Charger ending 1111 · label Home');
  await expect(page.getByRole('button', { name: 'Import 4 new sessions' })).toBeEnabled();

  // Choosing the file sent nothing from it and saved nothing.
  expect(importPosts(seen)).toEqual([]);
  expect(await api.sessions()).toEqual([]);

  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(page.getByTestId('import-preview')).toHaveCount(0);
  expect(importPosts(seen)).toEqual([]);
  expect(await api.sessions()).toEqual([]);
});

test('AC-113/116/118/121/122: confirming stores the sessions in UTC, sends no serial, creates no expense, uses only this API', async ({
  page,
  request,
  baseURL,
}) => {
  const api = await apiFor(request);
  await api.reset();
  const expensesBefore = await api.expenseIds();
  const seen = watchRequests(page);
  await page.goto('/');
  await signIn(page);
  await openCharging(page, 'Import');
  await chooseCsv(page, BASE_CSV);
  await expect(page.getByTestId('count-new')).toHaveText('New: 4');
  await expect(page.locator('body')).not.toContainText(SERIAL_A);
  await page.getByRole('button', { name: 'Import 4 new sessions' }).click();

  const result = page.getByTestId('import-result');
  await expect(result).toContainText('Created: 4');
  await expect(result).toContainText('Unchanged (already imported): 0');
  await expect(result).toContainText('Changed (stored values kept): 0');
  // The e2e stack has live readings off, so no session can have an odometer reading.
  await expect(result).toContainText('Created without an odometer reading: 4');
  await expect(page.locator('body')).not.toContainText(SERIAL_A);

  // AC-118/116: stored as UTC instants and whole Wh, under the label, with nothing else from the file.
  const rows = await api.sessions();
  expect(storedOf(rows).sort((a, b) => a.started.localeCompare(b.started))).toEqual(
    BASE.map(stored).sort((a, b) => a.started.localeCompare(b.started)),
  );
  expect(rows.every((r) => r.charger_label === 'Home')).toBe(true);
  expect(JSON.stringify(rows)).not.toContain('FAKE-SN');

  // AC-113/116: the request holds the label and, per session, exactly three keys. No serial.
  const posts = importPosts(seen);
  expect(posts).toHaveLength(1);
  const body = JSON.parse(posts[0]?.body ?? '{}') as {
    charger_label: string;
    sessions: Record<string, unknown>[];
  };
  expect(Object.keys(body).sort()).toEqual(['charger_label', 'sessions']);
  expect(body.sessions).toHaveLength(4);
  for (const s of body.sessions) {
    expect(Object.keys(s).sort()).toEqual(['ended_at', 'energy_wh', 'started_at']);
  }
  expect(seen.some((r) => r.url.includes('FAKE-SN') || r.body.includes('FAKE-SN'))).toBe(false);

  // AC-121: an import never creates an expense.
  expect(await api.expenseIds()).toEqual(expensesBefore);

  // AC-122: every request of the whole flow went to this origin.
  const origin = new URL(baseURL ?? 'http://localhost:4173').origin;
  const web = seen.filter((r) => /^https?:/.test(r.url));
  expect(web.length).toBeGreaterThan(0);
  expect(web.filter((r) => new URL(r.url).origin !== origin).map((r) => r.url)).toEqual([]);
});

test('AC-114: importing the same file again creates nothing, and a changed row is reported and skipped', async ({
  page,
  request,
}) => {
  const api = await apiFor(request);
  await api.reset();
  await api.seedSessions(BASE);
  await page.goto('/');
  await signIn(page);
  await openCharging(page, 'Import');

  await chooseCsv(page, BASE_CSV);
  await expect(page.getByTestId('count-new')).toHaveText('New: 0');
  await expect(page.getByTestId('count-imported')).toHaveText('Already imported: 4');
  await expect(page.getByTestId('sample-row').nth(0)).toContainText('(already imported)');
  await expect(
    page.getByText('Nothing new to import: every row is already imported.'),
  ).toBeVisible();
  await expect(page.getByRole('button', { name: 'Import 0 new sessions' })).toBeDisabled();

  // Same label and start as S1 but another energy, plus one new session.
  const changedS1: Session = { ...S1, kwh: '11.000', wh: 11_000 };
  await chooseCsv(
    page,
    csv(
      row(SERIAL_A, changedS1),
      row(SERIAL_A, S2),
      row(SERIAL_A, S3),
      row(SERIAL_A, S4),
      row(SERIAL_A, S5),
    ),
  );
  await expect(page.getByTestId('count-new')).toHaveText('New: 1');
  await expect(page.getByTestId('count-imported')).toHaveText('Already imported: 4');
  await expect(page.getByTestId('count-different')).toContainText(
    '1 of the already imported row has another end time or energy than the stored session.',
  );
  await expect(page.getByTestId('sample-row').nth(0)).toContainText(
    '(already imported, different from what is stored)',
  );
  await page.getByRole('button', { name: 'Import 1 new session' }).click();

  const result = page.getByTestId('import-result');
  await expect(result).toContainText('Created: 1');
  await expect(result).toContainText('Unchanged (already imported): 3');
  await expect(result).toContainText('Changed (stored values kept): 1');
  const changed = result.getByRole('list', { name: 'Changed sessions' });
  await expect(changed).toContainText('10.000 kWh');
  await expect(changed).toContainText('11.000 kWh');

  const rows = storedOf(await api.sessions());
  expect(rows).toHaveLength(5);
  expect(rows.find((r) => r.started === stored(S1).started)?.wh).toBe(10_000);
});

test('AC-113: a file with two chargers asks which one, imports only that one, and shows only its last four characters', async ({
  page,
  request,
}) => {
  const api = await apiFor(request);
  await api.reset();
  const seen = watchRequests(page);
  await page.goto('/');
  await signIn(page);
  await openCharging(page, 'Import');
  await page.getByLabel('Charger label').fill('Garage');
  await chooseCsv(page, csv(row(SERIAL_A, S1), row(SERIAL_B, S2), row(SERIAL_A, S3)));

  const picker = page.getByLabel('Charger in this file');
  await expect(picker).toBeVisible();
  await expect(page.getByText('Choose which charger to import.')).toBeVisible();
  await expect(page.getByTestId('import-preview')).toHaveCount(0);
  await expect(picker.locator('option')).toHaveText([
    'Choose a charger',
    'Charger ending 1111, 2 rows',
    'Charger ending 2222, 1 row',
  ]);
  await picker.selectOption({ label: 'Charger ending 1111, 2 rows' });
  await expect(page.getByTestId('import-charger')).toHaveText('Charger ending 1111 · label Garage');
  await expect(page.getByTestId('count-new')).toHaveText('New: 2');
  await expect(
    page.getByText('1 row of other chargers in the file will not be imported.'),
  ).toBeVisible();
  await expect(page.locator('body')).not.toContainText('FAKE-SN');
  await page.getByRole('button', { name: 'Import 2 new sessions' }).click();
  await expect(page.getByTestId('import-result')).toContainText('Created: 2');
  await expect(page.locator('body')).not.toContainText('FAKE-SN');

  const rows = await api.sessions();
  expect(rows.map((r) => r.charger_label)).toEqual(['Garage', 'Garage']);
  expect(storedOf(rows).map((r) => r.started)).toEqual([stored(S3).started, stored(S1).started]);
  expect(seen.some((r) => r.url.includes('FAKE-SN') || r.body.includes('FAKE-SN'))).toBe(false);
});

test('AC-118: sessions are grouped by Kuala Lumpur month, filter by month, and delete one or all after a confirmation', async ({
  page,
  request,
}) => {
  const api = await apiFor(request);
  await api.reset();
  await api.seedSessions(BASE);
  await api.addRate('2026-01-01', 3000);
  await page.goto('/');
  await signIn(page);
  await openCharging(page, 'Sessions');

  // Newest first. S4 starts at 01:00 on 1 November in KL (31 October in UTC) and is in November.
  const items = page.getByTestId('charge-session');
  await expect(items).toHaveCount(4);
  await expect(items.nth(0)).toContainText('7.250 kWh · Home');
  await expect(items.nth(1)).toContainText('12.000 kWh · Home');
  await expect(items.nth(2)).toContainText('20.500 kWh · Home');
  await expect(items.nth(3)).toContainText('10.000 kWh · Home');
  await expect(items.nth(3)).toContainText('Odometer at the start: no reading found');

  const summaries = page.getByTestId('month-summary');
  await expect(summaries).toHaveCount(2);
  const nov = month(page, 'November 2026');
  const oct = month(page, 'October 2026');
  await expect(summaries.nth(0)).toContainText('November 2026');
  await expect(figure(nov, 'Sessions')).toHaveText('2');
  await expect(figure(nov, 'Energy at the wall')).toHaveText('19.250 kWh');
  await expect(figure(oct, 'Sessions')).toHaveText('2');
  await expect(figure(oct, 'Energy at the wall')).toHaveText('30.500 kWh');
  await expect(oct.getByTestId('month-efficiency')).toHaveText('not enough odometer data');

  // The month filter limits both the summary and the list.
  await page.getByLabel('Month', { exact: true }).selectOption('2026-10');
  await expect(items).toHaveCount(2);
  await expect(summaries).toHaveCount(1);
  await expect(summaries.nth(0)).toContainText('October 2026');
  await page.getByLabel('Month', { exact: true }).selectOption({ label: 'All months' });
  await expect(items).toHaveCount(4);

  // Delete one: Cancel keeps it, confirming removes it from the list, the summary and the server.
  const dialog = page.getByRole('alertdialog');
  const deleteS1 = page.getByRole('button', { name: /^Delete 5 Oct 2026,? 20:00/ });
  await deleteS1.click();
  await expect(dialog).toContainText('Delete this session?');
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog).toHaveCount(0);
  expect(await api.sessions()).toHaveLength(4);
  await deleteS1.click();
  await dialog.getByRole('button', { name: 'Yes, delete' }).click();
  await expect(page.getByTestId('charging-notice')).toHaveText('Session deleted.');
  await expect(items).toHaveCount(3);
  await expect(figure(oct, 'Sessions')).toHaveText('1');
  await expect(figure(oct, 'Energy at the wall')).toHaveText('20.500 kWh');
  expect(await api.sessions()).toHaveLength(3);

  // Delete all: the rate stays.
  await page.getByRole('button', { name: 'Delete all sessions' }).click();
  await expect(dialog).toContainText('This deletes all 3 imported sessions. Your rates stay.');
  await dialog.getByRole('button', { name: 'Yes, delete all' }).click();
  await expect(page.getByTestId('charging-notice')).toHaveText('Deleted 3 sessions.');
  await expect(page.getByText('No home charging sessions yet.')).toBeVisible();
  expect(await api.sessions()).toEqual([]);
  expect(await api.rates()).toHaveLength(1);
});

test('AC-119: the rate form checks what is typed, refuses a second rate on one date, and marks the rate in force', async ({
  page,
  request,
}) => {
  const api = await apiFor(request);
  await api.reset();
  await page.goto('/');
  await signIn(page);
  await openCharging(page, 'Rate');
  await expect(page.getByText('No rate set.')).toBeVisible();

  const save = () => page.getByRole('button', { name: 'Save rate' }).click();
  const rate = page.getByLabel('Rate (sen per kWh)');
  const from = page.getByLabel('Effective from');

  await save();
  await expect(
    page.getByText('Enter the rate in sen per kWh, for example 30 or 31.5.', { exact: true }),
  ).toBeVisible();
  await rate.fill('0');
  await save();
  await expect(page.getByText('The rate must be more than 0 sen per kWh.')).toBeVisible();
  await rate.fill('31.555');
  await save();
  await expect(
    page.getByText(
      'Enter sen per kWh as a number with at most 2 decimals, for example 30 or 31.5.',
    ),
  ).toBeVisible();
  await rate.fill('1000.01');
  await save();
  await expect(
    page.getByText('The rate can be at most 1000 sen per kWh (RM 10.00).'),
  ).toBeVisible();
  await rate.fill('30');
  await from.fill('');
  await save();
  await expect(
    page.getByText('Enter the date the rate starts, from 1 January 2000.'),
  ).toBeVisible();
  expect(await api.rates()).toEqual([]);

  // 31.5 sen is stored as 3150 hundredths of a sen, and a date in the past is in force today.
  await rate.fill('31.5');
  await from.fill('2026-01-01');
  await save();
  await expect(page.getByTestId('rate-notice')).toHaveText('Rate saved.');
  const listed = page.getByTestId('charging-rate');
  await expect(listed).toHaveCount(1);
  await expect(listed.nth(0)).toContainText('31.50 sen per kWh');
  await expect(listed.nth(0)).toContainText('in force today');
  expect((await api.rates()).map((r) => [r.effective_from, r.rate_centisen_per_kwh])).toEqual([
    ['2026-01-01', 3150],
  ]);

  // A second rate on the same date is refused, and the first is untouched.
  await rate.fill('32');
  await from.fill('2026-01-01');
  await save();
  await expect(
    page.getByText('A rate already starts on that date. Delete it first, or choose another date.'),
  ).toBeVisible();
  expect((await api.rates()).map((r) => r.rate_centisen_per_kwh)).toEqual([3150]);

  // A rate that starts later is allowed and is not in force yet.
  await rate.fill('50');
  await from.fill(klDate(30));
  await save();
  await expect(page.getByTestId('rate-notice')).toHaveText('Rate saved.');
  await expect(listed).toHaveCount(2);
  await expect(listed.nth(0)).toContainText('50.00 sen per kWh');
  await expect(listed.nth(0)).toContainText('starts later');
  await expect(listed.nth(0)).not.toContainText('in force today');
  await expect(listed.nth(1)).toContainText('31.50 sen per kWh');
  await expect(listed.nth(1)).toContainText('in force today');
  expect((await api.rates()).map((r) => r.rate_centisen_per_kwh).sort((a, b) => a - b)).toEqual([
    3150, 5000,
  ]);
});

test('AC-119: a session is costed at the rate in force on its Kuala Lumpur start date, rounded to the sen', async ({
  page,
  request,
}) => {
  // Costs below are worked out by hand: Wh x centisen / 100,000 sen, rounded half up.
  //   at 31.50 sen: S1 315, S2 645.75 -> 646, S3 228.375 -> 228, S4 378
  //   at 40.00 sen: S3 290, S4 480
  const api = await apiFor(request);
  await api.reset();
  await api.seedSessions(BASE);
  await api.addRate('2026-11-01', 4000);
  await page.goto('/');
  await signIn(page);
  await openCharging(page, 'Sessions');

  const items = page.getByTestId('charge-session'); // S3, S4, S2, S1
  const nov = month(page, 'November 2026');
  const oct = month(page, 'October 2026');
  const costed = (at: string) => `estimated at your rate (${at})`;

  // The only rate starts on 1 November: the October sessions have none, and say so.
  await expect(items.nth(2)).toContainText('Cost: set a rate');
  await expect(items.nth(3)).toContainText('Cost: set a rate');
  await expect(oct.getByTestId('month-cost')).toHaveText('set a rate');
  // S4 starts on 1 November in Kuala Lumpur (31 October in UTC), so it is costed at 40.00 sen.
  await expect(items.nth(0)).toContainText(`Cost: RM 2.90 ${costed('40.00 sen per kWh')}`);
  await expect(items.nth(1)).toContainText(`Cost: RM 4.80 ${costed('40.00 sen per kWh')}`);
  await expect(nov.getByTestId('month-cost')).toContainText('RM 7.70');
  await expect(nov.getByTestId('month-cost')).toContainText('estimated at your rate');

  // An earlier rate costs October, and the November sessions keep the later one.
  await api.addRate('2026-01-01', 3150);
  await homeNav(page).getByRole('link', { name: 'Rate' }).click();
  await homeNav(page).getByRole('link', { name: 'Sessions' }).click();
  await expect(items).toHaveCount(4);
  await expect(items.nth(2)).toContainText(`Cost: RM 6.46 ${costed('31.50 sen per kWh')}`);
  await expect(items.nth(3)).toContainText(`Cost: RM 3.15 ${costed('31.50 sen per kWh')}`);
  await expect(items.nth(0)).toContainText('Cost: RM 2.90');
  await expect(oct.getByTestId('month-cost')).toContainText('RM 9.61');
  await expect(nov.getByTestId('month-cost')).toContainText('RM 7.70');
  await expect(oct.getByTestId('uncosted-note')).toHaveCount(0);

  // Deleting the November rate costs the November sessions at the rate before it.
  await homeNav(page).getByRole('link', { name: 'Rate' }).click();
  const november = page
    .getByTestId('charging-rate')
    .filter({ hasText: '40.00 sen per kWh' })
    .getByRole('button', { name: /^Delete the rate from/ });
  const dialog = page.getByRole('alertdialog');
  await november.click();
  await expect(dialog).toContainText('Delete this rate?');
  await dialog.getByRole('button', { name: 'Cancel' }).click();
  await expect(dialog).toHaveCount(0);
  expect(await api.rates()).toHaveLength(2);
  await november.click();
  await dialog.getByRole('button', { name: 'Yes, delete' }).click();
  await expect(page.getByTestId('rate-notice')).toHaveText('Rate deleted.');
  expect((await api.rates()).map((r) => r.rate_centisen_per_kwh)).toEqual([3150]);

  await homeNav(page).getByRole('link', { name: 'Sessions' }).click();
  await expect(items).toHaveCount(4);
  await expect(items.nth(0)).toContainText(`Cost: RM 2.28 ${costed('31.50 sen per kWh')}`);
  await expect(items.nth(1)).toContainText(`Cost: RM 3.78 ${costed('31.50 sen per kWh')}`);
  await expect(nov.getByTestId('month-cost')).toContainText('RM 6.06');
});

test('AC-109: offline, the three pages say they need a connection and offer nothing to send', async ({
  page,
  context,
  request,
}) => {
  await (await apiFor(request)).reset();
  await page.goto('/');
  await signIn(page);
  await openCharging(page, 'Sessions');
  await expect(page.getByText('No home charging sessions yet.')).toBeVisible();
  // Load the other two pages while online, so going offline only changes the connection.
  await homeNav(page).getByRole('link', { name: 'Import' }).click();
  await expect(page.getByLabel('ChargerSync CSV file')).toBeVisible();
  await homeNav(page).getByRole('link', { name: 'Rate' }).click();
  await expect(page.getByRole('button', { name: 'Save rate' })).toBeVisible();

  await context.setOffline(true);
  const offline = page.getByTestId('charging-offline');
  await expect(offline).toHaveText('Needs a connection.');
  await expect(page.getByRole('button', { name: 'Save rate' })).toHaveCount(0);
  await homeNav(page).getByRole('link', { name: 'Import' }).click();
  await expect(offline).toHaveText('Needs a connection.');
  await expect(page.getByLabel('ChargerSync CSV file')).toHaveCount(0);
  await homeNav(page).getByRole('link', { name: 'Sessions' }).click();
  await expect(offline).toHaveText('Needs a connection.');
  await expect(page.getByRole('button', { name: 'Delete all sessions' })).toHaveCount(0);

  await context.setOffline(false);
  await expect(offline).toHaveCount(0);
  await expect(page.getByText('No home charging sessions yet.')).toBeVisible();
});
