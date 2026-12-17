import { describe, expect, it, vi } from 'vitest';
import { ApiError, NetworkError } from '../src/api/client';
import type {
  ChargeSession,
  ChargeSessionImport,
  ChargeSessionImportResult,
  ChargeSessionPage,
} from '../src/api/types';
import {
  MAX_BATCH_SESSIONS,
  MAX_BODY_BYTES,
  describeImportFailure,
  loadStoredIndex,
  parseLabel,
  planBatches,
  previewRows,
  runImport,
  serialLabels,
  type ImportRow,
} from '../src/lib/chargerImport';

const bytes = (body: unknown) => new TextEncoder().encode(JSON.stringify(body)).length;

/** A file row n (row 2 is the first data row), starting n days after 2024-01-01 at 02:00 UTC. */
function row(n: number): ImportRow & { serial: string } {
  const start = Date.UTC(2024, 0, n, 2, 0);
  const iso = (ms: number) => `${new Date(ms).toISOString().slice(0, 19)}Z`;
  return {
    row: n + 1,
    serial: 'SN-TEST-1234',
    startedAt: iso(start),
    endedAt: iso(start + 3_600_000),
    energyWh: 10_000 + n,
  };
}
const rows = (count: number) => Array.from({ length: count }, (_, i) => row(i + 1));

function stored(over: Partial<ChargeSession> & Pick<ChargeSession, 'started_at'>): ChargeSession {
  return {
    id: '11111111-1111-4111-8111-111111111111',
    charger_label: 'Home',
    ended_at: over.started_at,
    energy_wh: 1000,
    odometer_km_at_start: null,
    rate_centisen_per_kwh: null,
    estimated_cost_minor: null,
    created_at: '2026-12-17T00:00:00Z',
    ...over,
  };
}

describe('AC-115: batches', () => {
  it('splits 2,000 rows into 10 batches of 200 that together hold every row once, in order', () => {
    const batches = planBatches('Home', rows(2000));
    expect(batches).toHaveLength(10);
    expect(batches.every((b) => b.body.sessions.length === MAX_BATCH_SESSIONS)).toBe(true);
    expect(batches.flatMap((b) => b.rows)).toEqual(Array.from({ length: 2000 }, (_, i) => i + 2));
    expect(batches.flatMap((b) => b.body.sessions.map((s) => s.started_at))).toEqual(
      rows(2000).map((r) => r.startedAt),
    );
  });

  it('keeps every body under 64 KiB and sends only the three contract keys per session', () => {
    for (const b of planBatches('Home', rows(2000))) {
      expect(bytes(b.body)).toBeLessThan(MAX_BODY_BYTES);
      expect(Object.keys(b.body).sort()).toEqual(['charger_label', 'sessions']);
      for (const s of b.body.sessions) {
        expect(Object.keys(s).sort()).toEqual(['ended_at', 'energy_wh', 'started_at']);
      }
    }
    // The serial is on every row given in, and on none of the bodies.
    expect(JSON.stringify(planBatches('Home', rows(300)))).not.toContain('SN-TEST');
  });

  it('puts the 201st session in a second request', () => {
    expect(planBatches('Home', rows(200)).map((b) => b.body.sessions.length)).toEqual([200]);
    expect(planBatches('Home', rows(201)).map((b) => b.body.sessions.length)).toEqual([200, 1]);
    expect(planBatches('Home', [])).toEqual([]);
  });

  it('starts a new request before the body would reach the byte limit', () => {
    // Small limits make the byte rule bind long before 200 sessions. The label has multi-byte
    // characters, so the sizes are UTF-8 bytes of the JSON that is sent.
    const label = 'Zuhause é€';
    const limit = 600;
    const batches = planBatches(label, rows(40), MAX_BATCH_SESSIONS, limit);
    expect(batches.length).toBeGreaterThan(3);
    for (const b of batches) expect(bytes(b.body)).toBeLessThan(limit);
    // Each request is as full as it can be: one more session would reach the limit.
    batches.slice(0, -1).forEach((b, i) => {
      const next = batches[i + 1]?.body.sessions[0];
      const extended = { ...b.body, sessions: [...b.body.sessions, next] };
      expect(bytes(extended)).toBeGreaterThanOrEqual(limit);
    });
    expect(batches.flatMap((b) => b.rows)).toEqual(Array.from({ length: 40 }, (_, i) => i + 2));
  });

  it('a full 200-session request with the longest values is still under 64 KiB', () => {
    const big = rows(200).map((r) => ({ ...r, energyWh: 1_000_000 }));
    const [only] = planBatches('€'.repeat(40), big);
    expect(only?.body.sessions).toHaveLength(200);
    expect(bytes(only?.body)).toBeLessThan(MAX_BODY_BYTES);
  });
});

describe('AC-110: the label', () => {
  it('trims and accepts 1 to 40 characters', () => {
    expect(parseLabel('  Home ')).toEqual({ ok: true, label: 'Home' });
    expect(parseLabel('x'.repeat(40)).ok).toBe(true);
    // 40 characters outside the basic plane are 80 UTF-16 units but 40 characters.
    expect(parseLabel('🚗'.repeat(40)).ok).toBe(true);
  });

  it('refuses a blank label and one of 41 characters', () => {
    expect(parseLabel('   ').ok).toBe(false);
    expect(parseLabel('').ok).toBe(false);
    const long = parseLabel('x'.repeat(41));
    expect(long).toEqual({ ok: false, error: 'The label can be at most 40 characters.' });
  });
});

describe('AC-113: naming a charger', () => {
  it('shows the last four characters only', () => {
    expect(serialLabels(['SN-TEST-1234', 'SN-TEST-5678'])).toEqual([
      'Charger ending 1234',
      'Charger ending 5678',
    ]);
  });

  it('tells two serials with the same ending apart by order, not by more of the number', () => {
    const labels = serialLabels(['AAA-1234', 'BBB-1234', 'CCC-9999']);
    expect(labels).toEqual([
      'Charger ending 1234 (1 of 2)',
      'Charger ending 1234 (2 of 2)',
      'Charger ending 9999',
    ]);
    expect(labels.join(' ')).not.toMatch(/AAA|BBB|CCC/);
  });

  it('names a blank serial', () => {
    expect(serialLabels([''])).toEqual(['Charger with no serial number']);
  });
});

describe('AC-110, AC-114: reading what is stored', () => {
  /** Newest first, two per page; counts how many pages were asked for. */
  function pager(all: ChargeSession[]) {
    const asked: Array<string | null> = [];
    const fetchPage = vi.fn((cursor: string | null): Promise<ChargeSessionPage> => {
      asked.push(cursor);
      const start = cursor === null ? 0 : Number(cursor);
      const items = all.slice(start, start + 2);
      return Promise.resolve({
        items,
        next_cursor: start + 2 < all.length ? String(start + 2) : null,
      });
    });
    return { fetchPage, asked };
  }
  const days = ['2026-05-05', '2026-05-04', '2026-05-03', '2026-05-02', '2026-05-01'].map((d) =>
    stored({ started_at: `${d}T02:00:00Z` }),
  );

  it('stops paging once a page reaches back past the earliest start in the file', async () => {
    const { fetchPage, asked } = pager(days);
    const index = await loadStoredIndex(Date.parse('2026-05-03T02:00:00Z'), fetchPage);
    // Page 1 ends at 05-04 (newer than the file's start), page 2 ends at 05-02 (older): stop.
    expect(asked).toEqual([null, '2']);
    expect(index.size).toBe(4);
  });

  it('reads every page when the file reaches back to the oldest stored session', async () => {
    const { fetchPage, asked } = pager(days);
    const index = await loadStoredIndex(Date.parse('2026-05-01T02:00:00Z'), fetchPage);
    expect(asked).toEqual([null, '2', '4']);
    expect(index.size).toBe(5);
  });

  it('asks once when nothing is stored', async () => {
    const { fetchPage, asked } = pager([]);
    expect((await loadStoredIndex(0, fetchPage)).size).toBe(0);
    expect(asked).toEqual([null]);
  });
});

describe('AC-114: new, already imported, different', () => {
  it('identifies a session by its label and start, and compares the end and energy', async () => {
    const [a, b, c] = rows(3);
    if (!a || !b || !c) throw new Error('rows');
    const index = await loadStoredIndex(0, () =>
      Promise.resolve({
        items: [
          stored({ started_at: a.startedAt, ended_at: a.endedAt, energy_wh: a.energyWh }),
          stored({ started_at: b.startedAt, ended_at: b.endedAt, energy_wh: b.energyWh + 1 }),
        ],
        next_cursor: null,
      }),
    );
    const p = previewRows('Home', [a, b, c], index);
    expect(p.statuses).toEqual(['same', 'different', 'new']);
    expect(p.counts).toEqual({ new: 1, same: 1, different: 1 });
    // Another label is another charger: the same start is new.
    expect(previewRows('Garage', [a, b, c], index).counts).toEqual({
      new: 3,
      same: 0,
      different: 0,
    });
  });

  it('compares instants, not text, so an offset form of the same time still matches', async () => {
    const [a] = rows(1);
    if (!a) throw new Error('rows');
    const index = await loadStoredIndex(0, () =>
      Promise.resolve({
        items: [
          stored({
            started_at: a.startedAt.replace('Z', '+00:00'),
            ended_at: a.endedAt.replace('Z', '.000000Z'),
            energy_wh: a.energyWh,
          }),
        ],
        next_cursor: null,
      }),
    );
    expect(previewRows('Home', [a], index).statuses).toEqual(['same']);
  });
});

describe('AC-115: sending and failing', () => {
  const result = (over: Partial<ChargeSessionImportResult> = {}): ChargeSessionImportResult => ({
    created: 0,
    unchanged: 0,
    changed: [],
    without_odometer: 0,
    ...over,
  });
  const never = () => false;

  it('sends the batches one after another and adds up the answers', async () => {
    const batches = planBatches('Home', rows(450)); // 200, 200, 50
    const order: number[] = [];
    let inFlight = 0;
    const send = vi.fn(async (body: ChargeSessionImport) => {
      inFlight += 1;
      expect(inFlight).toBe(1); // never two at once
      await Promise.resolve();
      order.push(body.sessions.length);
      inFlight -= 1;
      return result({ created: body.sessions.length - 1, unchanged: 1, without_odometer: 2 });
    });
    const progress: Array<[number, number]> = [];
    const outcome = await runImport(batches, send, never, (d, t) => progress.push([d, t]));
    expect(order).toEqual([200, 200, 50]);
    expect(outcome).toMatchObject({
      ok: true,
      batches: 3,
      totals: { created: 447, unchanged: 3, changed: [], withoutOdometer: 6 },
    });
    expect(progress).toEqual([
      [0, 3],
      [1, 3],
      [2, 3],
      [3, 3],
    ]);
  });

  it('collects the changed sessions from every batch', async () => {
    const changed = {
      started_at: '2026-01-01T02:00:00Z',
      stored_ended_at: '2026-01-01T03:00:00Z',
      received_ended_at: '2026-01-01T03:30:00Z',
      stored_energy_wh: 1000,
      received_energy_wh: 2000,
    };
    const outcome = await runImport(
      planBatches('Home', rows(250)),
      () => Promise.resolve(result({ changed: [changed] })),
      never,
      () => undefined,
    );
    expect(outcome.ok && outcome.totals.changed).toEqual([changed, changed]);
  });

  it('stops at the first failed batch, keeps what the earlier ones saved, and sends no more', async () => {
    const boom = new ApiError(500, 'internal_error', 'x');
    const send = vi
      .fn<(b: ChargeSessionImport) => Promise<ChargeSessionImportResult>>()
      .mockResolvedValueOnce(result({ created: 200 }))
      .mockRejectedValueOnce(boom);
    const batches = planBatches('Home', rows(1000));
    const outcome = await runImport(batches, send, never, () => undefined);
    expect(send).toHaveBeenCalledTimes(2);
    expect(outcome).toEqual({
      ok: false,
      totals: { created: 200, unchanged: 0, changed: [], withoutOdometer: 0 },
      batchesDone: 1,
      batchesTotal: 5,
      failedRows: batches[1]?.rows,
      error: boom,
    });
  });

  it('stops without an error when the caller says so, before the next batch', async () => {
    let calls = 0;
    const send = vi.fn(() => Promise.resolve(result({ created: 1 })));
    const outcome = await runImport(
      planBatches('Home', rows(500)),
      send,
      () => calls++ >= 1,
      () => undefined,
    );
    expect(send).toHaveBeenCalledTimes(1);
    expect(outcome).toMatchObject({ ok: false, error: null, totals: { created: 1 } });
  });
});

describe('AC-115: words for a failed batch', () => {
  const failedRows = [2, 3, 4, 5, 6];
  const issue = (field: string, text: string) => ({ field, issue: text });

  it('names the row of the file for a refused session', () => {
    const e = new ApiError(400, 'validation_error', 'Request failed validation.', [
      issue('sessions[3].energy_wh', 'must be at most 1000000'),
      issue('sessions[0].ended_at', 'must not be before started_at'),
    ]);
    expect(describeImportFailure(e, failedRows)).toEqual({
      message: 'Request failed validation.',
      details: [
        'Row 5, energy_wh: must be at most 1000000',
        'Row 2, ended_at: must not be before started_at',
      ],
    });
  });

  it('keeps the field name when it is not a row', () => {
    const e = new ApiError(400, 'validation_error', 'Request failed validation.', [
      issue('body', 'at most 20000 sessions in total'),
      issue('sessions[99].started_at', 'bad'),
    ]);
    expect(describeImportFailure(e, failedRows).details).toEqual([
      'body: at most 20000 sessions in total',
      'sessions[99].started_at: bad',
    ]);
  });

  it('uses the usual words for a server problem or a lost connection', () => {
    expect(describeImportFailure(new ApiError(500, 'internal_error', 'x'), failedRows)).toEqual({
      message: 'The server had a problem. Try again in a moment.',
      details: [],
    });
    expect(describeImportFailure(new NetworkError(), failedRows)).toEqual({
      message: 'The server is unavailable. Try again in a moment.',
      details: [],
    });
  });
});
