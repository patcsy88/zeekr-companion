import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent, { type UserEvent } from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../src/App';
import { setToken } from '../src/auth/session';
import type { ChargeSession } from '../src/api/types';
import {
  HEADER,
  SN,
  charging,
  csvFile,
  csvRow,
  csvRows,
  csvText,
  homeCharging,
  resetCharging,
  serveCharging,
  session,
  stopTracing,
  storageDump,
  traceRequests,
  type CsvRow,
} from './charging-helpers';
import { err, server } from './server';

function open(path = '/energy/charging/import') {
  window.history.pushState(null, '', path);
  setToken('tok-test', 3600);
  return userEvent.setup();
}

async function pick(user: UserEvent, text: string) {
  await user.upload(await screen.findByLabelText('ChargerSync CSV file'), csvFile(text));
}

const importButton = () => screen.findByRole('button', { name: /^Import \d/ });

/** A session already stored for this row of the file, with the stored values changed by `over`. */
const stored = (r: CsvRow, over: Partial<ChargeSession> = {}) =>
  session({
    started_at: r.startedAt,
    ended_at: r.endedAt,
    energy_wh: r.energyWh,
    odometer_km_at_start: null,
    rate_centisen_per_kwh: null,
    estimated_cost_minor: null,
    ...over,
  });

const wh = (r: CsvRow) => ({ started_at: r.startedAt, ended_at: r.endedAt, energy_wh: r.energyWh });

beforeEach(() => {
  resetCharging();
  serveCharging();
});
afterEach(stopTracing);

describe('AC-111: a file that is not a ChargerSync export', () => {
  it('refuses a wrong header with a plain message, shows no rows and sends nothing', async () => {
    const trace = traceRequests();
    const user = open();
    render(<App />);
    await pick(user, `Charger SN,Start Time,End Time,Energy,Duration\n${csvRow(0).line}\n`);
    expect(await screen.findByTestId('import-refused')).toHaveTextContent(
      'This is not a ChargerSync export. The first row must be exactly: Charger SN, Start Time, End Time, Energy, Duration, Cost',
    );
    expect(screen.queryByTestId('import-preview')).toBeNull();
    expect(screen.queryByTestId('sample-row')).toBeNull();
    expect(screen.queryByRole('button', { name: /^Import \d/ })).toBeNull();
    expect(homeCharging(trace)).toEqual([]);
  });

  it('refuses a semicolon-separated file', async () => {
    const user = open();
    render(<App />);
    await pick(user, `${HEADER.split(',').join(';')}\n${csvRow(0).line.split(',').join(';')}\n`);
    expect(await screen.findByTestId('import-refused')).toBeInTheDocument();
    expect(screen.queryByTestId('import-preview')).toBeNull();
  });

  it('says so when the header is right and there are no rows, and asks the server nothing', async () => {
    const trace = traceRequests();
    const user = open();
    render(<App />);
    await pick(user, `${HEADER}\n`);
    expect(await screen.findByTestId('import-empty')).toBeInTheDocument();
    expect(homeCharging(trace)).toEqual([]);
  });

  it('shows rejected rows and a disabled import when no row is readable', async () => {
    const trace = traceRequests();
    const user = open();
    render(<App />);
    await pick(user, `${HEADER}\n${SN},31/11/2024 10:00,1/12/2024 11:00,1.000kWh,1h0min0s,0\n`);
    const preview = await screen.findByTestId('import-preview');
    expect(within(preview).getByTestId('count-rejected')).toHaveTextContent('Rejected: 1');
    expect(within(preview).getByTestId('rejected-row')).toHaveTextContent(
      'Row 2: Start Time not understood',
    );
    expect(within(preview).getByRole('button', { name: /^Import 0 new/ })).toBeDisabled();
    expect(homeCharging(trace)).toEqual([]);
  });
});

describe('AC-110: choosing a file sends nothing; the preview needs no save', () => {
  const FILE_ROWS = () => {
    const [r0, r1, r2] = csvRows(3);
    if (!r0 || !r1 || !r2) throw new Error('rows');
    const bad = `${SN},31/11/2024 10:00,1/12/2024 11:00,1.000kWh,1h0min0s,0`;
    const mismatch = `${SN},5/1/2024 10:00,5/1/2024 11:00,1.000kWh,3h0min0s,0`;
    // A byte order mark and CRLF line endings, as a spreadsheet program writes them.
    const text = `\uFEFF${HEADER}\r\n${[r0.line, r1.line, r2.line, bad, mismatch].join('\r\n')}\r\n`;
    return { r0, r1, r2, text };
  };

  it('shows new, already imported and rejected rows, and the first rows in local time and kWh', async () => {
    const { r0, r1, text } = FILE_ROWS();
    charging.sessions = [stored(r0), stored(r1, { energy_wh: r1.energyWh + 1 })];
    const trace = traceRequests();
    const user = open();
    render(<App />);
    await pick(user, text);
    const preview = await screen.findByTestId('import-preview');
    expect(within(preview).getByTestId('count-new')).toHaveTextContent('New: 1');
    expect(within(preview).getByTestId('count-imported')).toHaveTextContent('Already imported: 2');
    expect(within(preview).getByTestId('count-rejected')).toHaveTextContent('Rejected: 2');
    expect(within(preview).getByTestId('count-different')).toHaveTextContent(
      '1 of the already imported row has another end time or energy than the stored session',
    );
    const rejected = within(preview).getAllByTestId('rejected-row');
    expect(rejected.map((r) => r.textContent)).toEqual([
      'Row 5: Start Time not understood',
      'Row 6: Duration does not match',
    ]);
    const sample = within(preview).getAllByTestId('sample-row');
    expect(sample.map((r) => r.textContent)).toEqual([
      'Row 2: 1 Jan 2024, 10:00 (KL) to 1 Jan 2024, 11:00 (KL), 10.000 kWh (already imported)',
      'Row 3: 2 Jan 2024, 10:00 (KL) to 2 Jan 2024, 11:00 (KL), 11.001 kWh (already imported, different from what is stored)',
      'Row 4: 3 Jan 2024, 10:00 (KL) to 3 Jan 2024, 11:00 (KL), 12.002 kWh (new)',
    ]);
    expect(within(preview).getByRole('button', { name: 'Import 1 new session' })).toBeEnabled();
    // Nothing was written: only the saved sessions were read.
    expect(homeCharging(trace).every((t) => t.method === 'GET')).toBe(true);
    expect(charging.imports).toEqual([]);
  });

  it('sends nothing from the file: the only requests read the saved sessions, with no file text in them', async () => {
    const { text } = FILE_ROWS();
    const trace = traceRequests();
    const user = open();
    render(<App />);
    await pick(user, text);
    await screen.findByTestId('import-preview');
    await new Promise((r) => setTimeout(r, 50));
    const home = homeCharging(trace);
    expect(home.length).toBeGreaterThan(0);
    for (const t of home) {
      expect(`${t.method} ${t.path}`).toBe('GET /api/v1/charge-sessions');
      expect(
        [...new URLSearchParams(t.search).keys()].every((k) => k === 'limit' || k === 'cursor'),
      ).toBe(true);
    }
    const all = JSON.stringify(trace);
    for (const part of ['SN-TEST', '2024', 'kWh', '1h0min']) expect(all).not.toContain(part);
    expect(trace.filter((t) => t.method !== 'GET')).toEqual([]);
  });

  it('Cancel clears the preview and the file and saves nothing', async () => {
    const { text } = FILE_ROWS();
    const user = open();
    render(<App />);
    await pick(user, text);
    const preview = await screen.findByTestId('import-preview');
    await user.click(within(preview).getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByTestId('import-preview')).toBeNull();
    expect(screen.getByLabelText<HTMLInputElement>('ChargerSync CSV file').files).toHaveLength(0);
    expect(charging.imports).toEqual([]);
    expect(charging.sessions).toEqual([]);
  });

  it('leaving the screen saves nothing', async () => {
    const { text } = FILE_ROWS();
    const user = open();
    render(<App />);
    await pick(user, text);
    await screen.findByTestId('import-preview');
    await user.click(
      within(screen.getByRole('navigation', { name: 'Home charging pages' })).getByRole('link', {
        name: 'Rate',
      }),
    );
    expect(await screen.findByRole('heading', { name: 'Charging rate' })).toBeInTheDocument();
    await new Promise((r) => setTimeout(r, 50));
    expect(charging.imports).toEqual([]);
    expect(charging.sessions).toEqual([]);
  });
});

describe('AC-110, AC-114: the label', () => {
  it('defaults to Home and sends the label the owner types', async () => {
    const user = open();
    render(<App />);
    const label = await screen.findByLabelText('Charger label');
    expect(label).toHaveValue('Home');
    await user.clear(label);
    await user.type(label, '  Garage ');
    await pick(user, csvText(csvRows(2)));
    await user.click(await importButton());
    await screen.findByTestId('import-result');
    expect(charging.imports.map((b) => b.charger_label)).toEqual(['Garage']);
    expect(charging.sessions.map((s) => s.charger_label)).toEqual(['Garage', 'Garage']);
  });

  it('refuses a blank label and one of 41 characters, with no preview and no import', async () => {
    const user = open();
    render(<App />);
    const label = await screen.findByLabelText('Charger label');
    await pick(user, csvText(csvRows(2)));
    await screen.findByTestId('import-preview');
    await user.clear(label);
    expect(
      await screen.findByText('Enter a label for this charger, for example Home.'),
    ).toBeInTheDocument();
    expect(screen.queryByTestId('import-preview')).toBeNull();
    expect(screen.queryByRole('button', { name: /^Import \d/ })).toBeNull();
    await user.type(label, 'x'.repeat(41));
    expect(await screen.findByText('The label can be at most 40 characters.')).toBeInTheDocument();
    await user.clear(label);
    await user.type(label, 'x'.repeat(40));
    expect(await importButton()).toBeEnabled();
    expect(charging.imports).toEqual([]);
  });

  it('a session is identified by its label and start: another label makes every row new', async () => {
    const rows = csvRows(3);
    charging.sessions = rows.map((r) => stored(r));
    const user = open();
    render(<App />);
    await pick(user, csvText(rows));
    expect(await screen.findByTestId('count-new')).toHaveTextContent('New: 0');
    expect(screen.getByTestId('count-imported')).toHaveTextContent('Already imported: 3');
    const label = screen.getByLabelText('Charger label');
    await user.clear(label);
    await user.type(label, 'Garage');
    expect(await screen.findByTestId('count-new')).toHaveTextContent('New: 3');
    expect(screen.getByTestId('count-imported')).toHaveTextContent('Already imported: 0');
  });
});

describe('AC-113: serial numbers', () => {
  const A = SN;
  const B = 'SN-TEST-5678';
  const mixed = () => csvText([...csvRows(3, A), ...csvRows(2, B, 100)]);

  it('shows one charger by its last four characters beside the label, with no picker', async () => {
    const user = open();
    render(<App />);
    await pick(user, csvText(csvRows(2)));
    expect(await screen.findByTestId('import-charger')).toHaveTextContent('Charger ending 1234');
    expect(screen.queryByLabelText('Charger in this file')).toBeNull();
    expect(document.body.innerHTML).not.toContain('SN-TEST');
  });

  it('makes the owner pick one of several chargers and imports only that one', async () => {
    const user = open();
    render(<App />);
    await pick(user, mixed());
    const picker = await screen.findByLabelText('Charger in this file');
    expect(screen.queryByTestId('import-preview')).toBeNull();
    expect(screen.getByText('Choose which charger to import.')).toBeInTheDocument();
    expect(
      within(picker)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual(['Choose a charger', 'Charger ending 1234, 3 rows', 'Charger ending 5678, 2 rows']);
    await user.selectOptions(picker, 'Charger ending 5678, 2 rows');
    expect(await screen.findByTestId('count-new')).toHaveTextContent('New: 2');
    expect(
      screen.getByText(/3 rows of other chargers in the file will not be imported/),
    ).toBeInTheDocument();
    await user.click(await importButton());
    await screen.findByTestId('import-result');
    expect(charging.imports).toHaveLength(1);
    expect(charging.imports[0]?.sessions).toEqual(csvRows(2, B, 100).map(wh));
    expect(charging.sessions).toHaveLength(2);
  });

  it('tells two chargers with the same ending apart by order, never by more of the number', async () => {
    const user = open();
    render(<App />);
    await pick(user, csvText([...csvRows(1, 'AAA-1234'), ...csvRows(1, 'BBB-1234', 50)]));
    const picker = await screen.findByLabelText('Charger in this file');
    expect(
      within(picker)
        .getAllByRole('option')
        .map((o) => o.textContent),
    ).toEqual([
      'Choose a charger',
      'Charger ending 1234 (1 of 2), 1 row',
      'Charger ending 1234 (2 of 2), 1 row',
    ]);
    expect(document.body.innerHTML).not.toMatch(/AAA|BBB/);
  });

  it('never puts the full serial in a request, in storage, in the address or in a log', async () => {
    const consoleSpies = (['log', 'info', 'warn', 'error', 'debug'] as const).map((m) =>
      vi.spyOn(console, m),
    );
    const trace = traceRequests();
    const user = open();
    render(<App />);
    await pick(user, mixed());
    await user.selectOptions(await screen.findByLabelText('Charger in this file'), '1');
    await user.click(await importButton());
    await screen.findByTestId('import-result');
    await new Promise((r) => setTimeout(r, 50));

    expect(trace.some((t) => t.method === 'POST')).toBe(true);
    const sent = JSON.stringify(trace);
    for (const part of ['SN-TEST', 'TEST-1234', 'TEST-5678']) expect(sent).not.toContain(part);
    expect(await storageDump()).not.toContain('SN-TEST');
    expect(window.location.href).not.toContain('SN');
    expect(document.body.innerHTML).not.toContain('SN-TEST');
    expect(JSON.stringify(consoleSpies.map((s) => s.mock.calls))).not.toContain('SN-TEST');
    // Every key the server was given is one the contract names.
    for (const body of charging.imports) {
      expect(Object.keys(body).sort()).toEqual(['charger_label', 'sessions']);
      for (const s of body.sessions) {
        expect(Object.keys(s).sort()).toEqual(['ended_at', 'energy_wh', 'started_at']);
      }
    }
  });
});

describe('AC-110, AC-114: confirming and the result', () => {
  it('sends one batch with exactly the contract keys, then shows what was created', async () => {
    const rows = csvRows(3);
    const user = open();
    render(<App />);
    await pick(user, csvText(rows));
    await user.click(await importButton());
    const result = await screen.findByTestId('import-result');
    expect(charging.imports).toEqual([{ charger_label: 'Home', sessions: rows.map(wh) }]);
    expect(result).toHaveTextContent('Created: 3');
    expect(result).toHaveTextContent('Unchanged (already imported): 0');
    expect(result).toHaveTextContent('Changed (stored values kept): 0');
    expect(result).toHaveTextContent('Created without an odometer reading: 3');
    expect(result).toHaveTextContent('no stored live reading with an odometer was found');
    expect(within(result).getByRole('link', { name: 'View the sessions' })).toHaveAttribute(
      'href',
      '/energy/charging',
    );
    // The form is ready for another file.
    expect(screen.queryByTestId('import-preview')).toBeNull();
    expect(screen.getByLabelText<HTMLInputElement>('ChargerSync CSV file').files).toHaveLength(0);
  });

  it('reports a changed session with the stored and the received values, and keeps the stored ones', async () => {
    const [r0, r1, r2] = csvRows(3);
    if (!r0 || !r1 || !r2) throw new Error('rows');
    charging.sessions = [stored(r0, { energy_wh: r0.energyWh + 5 })];
    const user = open();
    render(<App />);
    await pick(user, csvText([r0, r1, r2]));
    await user.click(await importButton());
    const result = await screen.findByTestId('import-result');
    expect(result).toHaveTextContent('Created: 2');
    expect(result).toHaveTextContent('Changed (stored values kept): 1');
    const changed = within(result).getByRole('list', { name: 'Changed sessions' });
    expect(changed).toHaveTextContent('1 Jan 2024, 10:00 (KL)');
    expect(changed).toHaveTextContent('stored end 1 Jan 2024, 11:00 (KL) and 10.005 kWh');
    expect(changed).toHaveTextContent('in the file end 1 Jan 2024, 11:00 (KL) and 10.000 kWh');
    expect(charging.sessions.find((s) => s.started_at === r0.startedAt)?.energy_wh).toBe(10_005);
  });

  it('importing the same file again creates nothing: every row shows as already imported', async () => {
    const rows = csvRows(5);
    const user = open();
    render(<App />);
    await pick(user, csvText(rows));
    await user.click(await importButton());
    await screen.findByTestId('import-result');
    await pick(user, csvText(rows));
    expect(await screen.findByTestId('count-new')).toHaveTextContent('New: 0');
    expect(screen.getByTestId('count-imported')).toHaveTextContent('Already imported: 5');
    expect(
      screen.getByText('Nothing new to import: every row is already imported.'),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /^Import 0 new/ })).toBeDisabled();
    expect(charging.imports).toHaveLength(1);
    expect(charging.sessions).toHaveLength(5);
  });
});

describe('AC-115: batches', () => {
  // 2,000 days that all end before today (a row that ends in the future is refused).
  const BIG = () => csvRows(2000, SN, -2100);
  const expected = (rows: CsvRow[]) =>
    rows.map((r) => `${r.startedAt}|${r.endedAt}|${String(r.energyWh)}`).sort();
  const storedSet = () =>
    charging.sessions.map((s) => `${s.started_at}|${s.ended_at}|${String(s.energy_wh)}`).sort();

  it('imports 2,000 rows in several batches, each under 200 sessions and 64 KiB, to the same result as one', async () => {
    const rows = BIG();
    const user = open();
    render(<App />);
    await pick(user, csvText(rows, '\r\n'));
    expect(await screen.findByTestId('count-new')).toHaveTextContent('New: 2,000');
    expect(screen.getByText(/2,000 rows will be sent in 10 batches/)).toBeInTheDocument();
    await user.click(await importButton());
    const result = await screen.findByTestId('import-result', {}, { timeout: 15000 });
    expect(result).toHaveTextContent('Created: 2,000');
    expect(charging.imports).toHaveLength(10);
    expect(charging.imports.every((b) => b.sessions.length <= 200)).toBe(true);
    expect(charging.importBytes.every((n) => n < 64 * 1024)).toBe(true);
    // The server holds exactly the 2,000 sessions of the file, each once.
    expect(storedSet()).toEqual(expected(rows));
    expect(new Set(charging.sessions.map((s) => s.started_at)).size).toBe(2000);
  });

  it('a failed batch stops the import, says how many rows were saved, and running it again completes it without duplicates', async () => {
    const rows = BIG();
    charging.importOverride.set(2, () => err(500, 'internal_error', 'Internal server error.'));
    const user = open();
    render(<App />);
    await pick(user, csvText(rows));
    await user.click(await importButton());
    const failure = await screen.findByTestId('import-failure', {}, { timeout: 15000 });
    expect(failure).toHaveTextContent('The import stopped at batch 3 of 10.');
    expect(failure).toHaveTextContent('The server had a problem');
    expect(failure).toHaveTextContent('400 new sessions were saved before it stopped');
    expect(failure).toHaveTextContent('Nothing is duplicated if you run the same import again');
    expect(charging.imports).toHaveLength(3); // no batch after the failed one
    expect(charging.sessions).toHaveLength(400);
    expect(screen.queryByTestId('import-result')).toBeNull();

    // The same import again: the server is back.
    charging.importOverride.clear();
    await user.click(screen.getByRole('button', { name: 'Check again' }));
    await waitFor(() => {
      expect(screen.getByTestId('count-new')).toHaveTextContent('New: 1,600');
    });
    expect(screen.getByTestId('count-imported')).toHaveTextContent('Already imported: 400');
    await user.click(await importButton());
    const result = await screen.findByTestId('import-result', {}, { timeout: 15000 });
    expect(result).toHaveTextContent('Created: 1,600');
    expect(result).toHaveTextContent('Unchanged (already imported): 400');
    expect(screen.queryByTestId('import-failure')).toBeNull();
    expect(storedSet()).toEqual(expected(rows));
    expect(new Set(charging.sessions.map((s) => s.started_at)).size).toBe(2000);
  });

  it('names the row of the file when the server refuses a session (400)', async () => {
    charging.importOverride.set(0, () =>
      err(400, 'validation_error', 'Request failed validation.', [
        { field: 'sessions[3].energy_wh', issue: 'must be 1 to 1000000' },
      ]),
    );
    const user = open();
    render(<App />);
    await pick(user, csvText(csvRows(10)));
    await user.click(await importButton());
    const failure = await screen.findByTestId('import-failure');
    expect(failure).toHaveTextContent('The import stopped at batch 1 of 1.');
    expect(failure).toHaveTextContent('Request failed validation.');
    expect(failure).toHaveTextContent('Row 5, energy_wh: must be 1 to 1000000'); // the 4th session is row 5
    expect(failure).toHaveTextContent('No sessions were saved.');
    expect(charging.sessions).toEqual([]);
  });

  it('keeps the report on screen when the connection is lost in the middle', async () => {
    charging.importOverride.set(1, () => {
      // The phone loses its connection: this request and every one after it fail.
      server.use(http.all('*', () => HttpResponse.error()));
      return HttpResponse.error();
    });
    const user = open();
    render(<App />);
    await pick(user, csvText(csvRows(450)));
    await user.click(await importButton());
    const failure = await screen.findByTestId('import-failure');
    expect(failure).toHaveTextContent('The import stopped at batch 2 of 3.');
    expect(failure).toHaveTextContent('The server is unavailable');
    expect(failure).toHaveTextContent('200 new sessions were saved before it stopped');
    expect(await screen.findByText('Needs a connection.')).toBeInTheDocument();
    expect(screen.queryByLabelText('ChargerSync CSV file')).toBeNull();
    expect(charging.sessions).toHaveLength(200);
  });

  it('asks for the password again when a batch gets a 401', async () => {
    charging.importOverride.set(0, () => err(401, 'unauthenticated', 'Expired.'));
    const user = open();
    render(<App />);
    await pick(user, csvText(csvRows(3)));
    await user.click(await importButton());
    expect(await screen.findByText(/Your session ended/)).toBeInTheDocument();
    expect(charging.sessions).toEqual([]);
  });

  it('stops sending when the owner leaves the screen after confirming', async () => {
    // The tsconfig library (ES2023) has no Promise.withResolvers, so the executor form is used.
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    charging.importOverride.set(0, async () => {
      await gate;
      return HttpResponse.json({ created: 200, unchanged: 0, changed: [], without_odometer: 0 });
    });
    const user = open();
    const { unmount } = render(<App />);
    await pick(user, csvText(csvRows(600)));
    await user.click(await importButton());
    await waitFor(() => {
      expect(charging.imports).toHaveLength(1);
    });
    expect(screen.getByTestId('import-progress')).toHaveTextContent('Sending batch 1 of 3');
    unmount();
    release();
    await new Promise((r) => setTimeout(r, 100));
    expect(charging.imports).toHaveLength(1);
  });
});

describe('AC-110: loading what is already saved', () => {
  it('shows the API error in words, with a way to try again', async () => {
    server.use(
      http.get('*/api/v1/charge-sessions', () =>
        err(500, 'internal_error', 'Internal server error.'),
      ),
    );
    const user = open();
    render(<App />);
    await pick(user, csvText(csvRows(2)));
    expect(
      await screen.findByText('The server had a problem. Try again in a moment.'),
    ).toBeInTheDocument();
    expect(screen.queryByTestId('import-preview')).toBeNull();
    server.resetHandlers();
    serveCharging();
    await user.click(screen.getByRole('button', { name: 'Try again' }));
    expect(await screen.findByTestId('count-new')).toHaveTextContent('New: 2');
  });

  it('reads the pages of saved sessions back to the earliest start in the file', async () => {
    const rows = csvRows(250);
    charging.sessions = rows.map((r) => stored(r)); // 250 stored, 100 per page
    const user = open();
    render(<App />);
    await pick(user, csvText(rows));
    expect(await screen.findByTestId('count-imported')).toHaveTextContent('Already imported: 250');
    expect(charging.lists.map((q) => new URLSearchParams(q).get('cursor'))).toEqual([
      null,
      '100',
      '200',
    ]);
    expect(charging.lists.every((q) => new URLSearchParams(q).get('limit') === '100')).toBe(true);
  });
});

describe('AC-122, AC-109: only this API, and nothing kept on the device', () => {
  it('import, list, summary and rate pages call this API and nothing else', async () => {
    server.use(
      http.get('*/api/v1/live-vehicle', () => err(500, 'internal_error', 'Not needed here.')),
    );
    charging.summary = {
      currency: 'MYR',
      months: [
        {
          month: '2024-01',
          sessions: 2,
          energy_wh: 21_001,
          estimated_cost_minor: null,
          uncosted_sessions: 2,
          efficiency: {
            status: 'not_enough_odometer_data',
            wh_per_100_km: null,
            distance_km: null,
            energy_wh: null,
            coverage: null,
          },
        },
      ],
    };
    const trace = traceRequests();
    const user = open('/energy');
    render(<App />);
    const entry = await screen.findByRole('region', { name: 'Home charging' });
    await user.click(within(entry).getByRole('link', { name: 'Import' }));
    await pick(user, csvText(csvRows(2)));
    await user.click(await importButton());
    await user.click(await screen.findByRole('link', { name: 'View the sessions' }));
    await screen.findAllByTestId('charge-session');
    await user.click(
      within(screen.getByRole('navigation', { name: 'Home charging pages' })).getByRole('link', {
        name: 'Rate',
      }),
    );
    await user.type(await screen.findByLabelText('Rate (sen per kWh)'), '30');
    await user.click(screen.getByRole('button', { name: 'Save rate' }));
    await screen.findByTestId('rate-notice');

    expect(trace.length).toBeGreaterThan(8);
    for (const t of trace) {
      expect(t.host).toBe('localhost:3000');
      expect(t.path.startsWith('/api/v1/')).toBe(true);
    }
    const seen = new Set(
      homeCharging(trace).map(
        (t) => `${t.method} ${t.path.replace(/[0-9a-f]{8}-[0-9a-f-]{27}/, ':id')}`,
      ),
    );
    expect([...seen].sort()).toEqual([
      'GET /api/v1/charge-sessions',
      'GET /api/v1/charge-sessions/summary',
      'GET /api/v1/charging-rates',
      'POST /api/v1/charge-sessions/import',
      'POST /api/v1/charging-rates',
    ]);
    // Nothing was cached on the phone or queued for later.
    const dump = await storageDump();
    expect(dump).not.toMatch(/started_at|energy_wh|rate_centisen|charge-session|charging-rate/);
    expect(dump).not.toContain('SN-TEST');
  });
});
