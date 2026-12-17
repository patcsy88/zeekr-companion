import { http, HttpResponse } from 'msw';
import type {
  ChargeSession,
  ChargeSessionImport,
  ChargeSessionSummary,
  ChargingRate,
} from '../src/api/types';
import { getDb } from '../src/storage/db';
import { uuid } from '../src/lib/uuid';
import { err, server } from './server';

/** A placeholder serial: never a real one. */
export const SN = 'SN-TEST-1234';
export const HEADER = 'Charger SN,Start Time,End Time,Energy,Duration,Cost';
const STAMP = '2026-12-17T00:00:00Z';

export interface CsvRow {
  line: string;
  startedAt: string;
  endedAt: string;
  energyWh: number;
}

/**
 * File row n: the n-th day from 1 January 2024, 10:00 to 11:00 Kuala Lumpur time (02:00 to 03:00 UTC),
 * 10.nnn kWh. `offset` shifts the day so two serials can hold different sessions.
 */
export function csvRow(n: number, sn = SN, offset = 0): CsvRow {
  const day = new Date(Date.UTC(2024, 0, 1 + n + offset));
  const date = `${String(day.getUTCDate())}/${String(day.getUTCMonth() + 1)}/${String(day.getUTCFullYear())}`;
  const kwh = 10 + (n % 40);
  const milli = n % 1000;
  const iso = (hour: number) =>
    `${new Date(Date.UTC(2024, 0, 1 + n + offset, hour)).toISOString().slice(0, 19)}Z`;
  return {
    line: `${sn},${date} 10:00,${date} 11:00,${String(kwh)}.${String(milli).padStart(3, '0')}kWh,1h0min0s,0.00`,
    startedAt: iso(2),
    endedAt: iso(3),
    energyWh: kwh * 1000 + milli,
  };
}

export const csvRows = (count: number, sn = SN, offset = 0) =>
  Array.from({ length: count }, (_, i) => csvRow(i, sn, offset));

export const csvText = (rows: readonly CsvRow[], eol = '\n') =>
  `${HEADER}${eol}${rows.map((r) => r.line).join(eol)}${eol}`;

export const csvFile = (text: string, name = 'sessions.csv') =>
  new File([text], name, { type: 'text/csv' });

export interface ChargingFake {
  sessions: ChargeSession[];
  rates: ChargingRate[];
  summary: ChargeSessionSummary;
  /** Every import request body, in order, including refused ones. */
  imports: ChargeSessionImport[];
  /** The size in bytes of each import request body. */
  importBytes: number[];
  /** Answers for import request number n (0 is the first), instead of the normal one. */
  importOverride: Map<number, () => Response | Promise<Response>>;
  /** The query string of every GET /charge-sessions. */
  lists: string[];
  /** Page size the fake list uses regardless of `limit`. */
  pageCap: number | null;
  deletes: string[];
  deleteAlls: string[];
  ratePosts: ChargingRateBody[];
  /** Status to answer the next rate POSTs with, one per call (0 = succeed). */
  ratePostFailures: number[];
  rateDeletes: string[];
}

interface ChargingRateBody {
  id: string;
  effective_from: string;
  rate_centisen_per_kwh: number;
}

const emptySummary = (): ChargeSessionSummary => ({ currency: 'MYR', months: [] });

export const charging: ChargingFake = {
  sessions: [],
  rates: [],
  summary: emptySummary(),
  imports: [],
  importBytes: [],
  importOverride: new Map(),
  lists: [],
  pageCap: null,
  deletes: [],
  deleteAlls: [],
  ratePosts: [],
  ratePostFailures: [],
  rateDeletes: [],
};

export function resetCharging(): void {
  charging.sessions = [];
  charging.rates = [];
  charging.summary = emptySummary();
  charging.imports = [];
  charging.importBytes = [];
  charging.importOverride = new Map();
  charging.lists = [];
  charging.pageCap = null;
  charging.deletes = [];
  charging.deleteAlls = [];
  charging.ratePosts = [];
  charging.ratePostFailures = [];
  charging.rateDeletes = [];
}

/** A stored session with a cost, for the list tests. */
export function session(over: Partial<ChargeSession> = {}): ChargeSession {
  return {
    id: uuid(),
    charger_label: 'Home',
    started_at: '2026-12-11T06:30:00Z',
    ended_at: '2026-12-11T23:18:00Z',
    energy_wh: 87_424,
    odometer_km_at_start: 15_230,
    rate_centisen_per_kwh: 3000,
    estimated_cost_minor: 2623,
    created_at: STAMP,
    ...over,
  };
}

/** The month of a UTC timestamp in Kuala Lumpur (UTC+8). */
export const klMonth = (iso: string) =>
  new Date(Date.parse(iso) + 8 * 3_600_000).toISOString().slice(0, 7);

const newestFirst = (a: ChargeSession, b: ChargeSession) =>
  Date.parse(b.started_at) - Date.parse(a.started_at) || (a.id < b.id ? 1 : -1);

/** The first thing the contract would refuse in an import body, or null. */
function importProblem(
  text: string,
  body: ChargeSessionImport,
): { field: string; issue: string } | null {
  const keys = Object.keys(body).sort().join(',');
  if (keys !== 'charger_label,sessions') return { field: 'body', issue: 'unknown or missing key' };
  if (new TextEncoder().encode(text).length >= 64 * 1024)
    return { field: 'body', issue: 'too large' };
  const label = body.charger_label.trim();
  if (label.length < 1 || Array.from(label).length > 40) {
    return { field: 'charger_label', issue: 'must be 1 to 40 characters' };
  }
  if (body.sessions.length < 1 || body.sessions.length > 200) {
    return { field: 'sessions', issue: 'must hold 1 to 200 sessions' };
  }
  const seen = new Set<string>();
  for (const [i, s] of body.sessions.entries()) {
    if (Object.keys(s).sort().join(',') !== 'ended_at,energy_wh,started_at') {
      return {
        field: `sessions[${String(i)}]`,
        issue: 'must have exactly started_at, ended_at, energy_wh',
      };
    }
    if (!/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$/.test(s.started_at)) {
      return {
        field: `sessions[${String(i)}].started_at`,
        issue: 'must be a UTC time ending in Z',
      };
    }
    if (!Number.isInteger(s.energy_wh) || s.energy_wh < 1 || s.energy_wh > 1_000_000) {
      return { field: `sessions[${String(i)}].energy_wh`, issue: 'must be 1 to 1000000' };
    }
    if (Date.parse(s.ended_at) < Date.parse(s.started_at)) {
      return { field: `sessions[${String(i)}].ended_at`, issue: 'must not be before started_at' };
    }
    if (seen.has(s.started_at)) {
      return { field: `sessions[${String(i)}].started_at`, issue: 'duplicate in this request' };
    }
    seen.add(s.started_at);
  }
  return null;
}

/** Registers the eight home charger routes on the shared mock server, backed by `charging`. */
export function serveCharging(): void {
  server.use(
    http.post('*/api/v1/charge-sessions/import', async ({ request }) => {
      const text = await request.text();
      const body = JSON.parse(text) as ChargeSessionImport;
      const attempt = charging.imports.length;
      charging.imports.push(body);
      charging.importBytes.push(new TextEncoder().encode(text).length);
      const override = charging.importOverride.get(attempt);
      if (override) return override();
      const problem = importProblem(text, body);
      if (problem) return err(400, 'validation_error', 'Request failed validation.', [problem]);
      const label = body.charger_label.trim();
      let created = 0;
      let unchanged = 0;
      const changed: Array<Record<string, unknown>> = [];
      for (const s of body.sessions) {
        const found = charging.sessions.find(
          (x) => x.charger_label === label && Date.parse(x.started_at) === Date.parse(s.started_at),
        );
        if (!found) {
          charging.sessions.push(
            session({
              charger_label: label,
              started_at: s.started_at,
              ended_at: s.ended_at,
              energy_wh: s.energy_wh,
              odometer_km_at_start: null,
              rate_centisen_per_kwh: null,
              estimated_cost_minor: null,
            }),
          );
          created += 1;
        } else if (found.ended_at === s.ended_at && found.energy_wh === s.energy_wh) {
          unchanged += 1;
        } else {
          changed.push({
            started_at: found.started_at,
            stored_ended_at: found.ended_at,
            received_ended_at: s.ended_at,
            stored_energy_wh: found.energy_wh,
            received_energy_wh: s.energy_wh,
          });
        }
      }
      return HttpResponse.json({ created, unchanged, changed, without_odometer: created });
    }),
    // The summary is whatever a test set, except that no sessions means no months.
    http.get('*/api/v1/charge-sessions/summary', () =>
      HttpResponse.json(charging.sessions.length === 0 ? emptySummary() : charging.summary),
    ),
    http.get('*/api/v1/charge-sessions', ({ request }) => {
      const url = new URL(request.url);
      charging.lists.push(url.search);
      const limit = Math.min(Number(url.searchParams.get('limit') ?? 50), charging.pageCap ?? 100);
      const month = url.searchParams.get('month');
      const start = Number(url.searchParams.get('cursor') ?? 0);
      const all = charging.sessions
        .filter((s) => month === null || klMonth(s.started_at) === month)
        .sort(newestFirst);
      return HttpResponse.json({
        items: all.slice(start, start + limit),
        next_cursor: start + limit < all.length ? String(start + limit) : null,
      });
    }),
    http.delete('*/api/v1/charge-sessions/:id', ({ params }) => {
      const id = String(params.id);
      charging.deletes.push(id);
      const at = charging.sessions.findIndex((s) => s.id === id);
      if (at < 0) return err(404, 'not_found', 'Session not found.');
      charging.sessions.splice(at, 1);
      return new HttpResponse(null, { status: 204 });
    }),
    http.delete('*/api/v1/charge-sessions', ({ request }) => {
      const url = new URL(request.url);
      charging.deleteAlls.push(url.search);
      if (url.searchParams.get('confirm') !== 'delete_all') {
        return err(400, 'validation_error', 'Request failed validation.', [
          { field: 'confirm', issue: 'must be delete_all' },
        ]);
      }
      const deleted = charging.sessions.length;
      charging.sessions = [];
      return HttpResponse.json({ deleted });
    }),
    http.get('*/api/v1/charging-rates', () =>
      HttpResponse.json({
        items: [...charging.rates].sort((a, b) => (a.effective_from < b.effective_from ? 1 : -1)),
      }),
    ),
    http.post('*/api/v1/charging-rates', async ({ request }) => {
      const body = (await request.json()) as ChargingRateBody;
      charging.ratePosts.push(body);
      const failure = charging.ratePostFailures.shift() ?? 0;
      if (failure !== 0) return err(failure, 'internal_error', 'Internal server error.');
      const same = charging.rates.find((r) => r.id === body.id);
      if (same) {
        return same.effective_from === body.effective_from &&
          same.rate_centisen_per_kwh === body.rate_centisen_per_kwh
          ? HttpResponse.json(same, { status: 200 })
          : err(409, 'conflict', 'A rate with this id already exists with different content.');
      }
      if (charging.rates.some((r) => r.effective_from === body.effective_from)) {
        return err(409, 'conflict', 'A rate already starts on that date.');
      }
      const rate: ChargingRate = { ...body, created_at: STAMP };
      charging.rates.push(rate);
      return HttpResponse.json(rate, { status: 201 });
    }),
    http.delete('*/api/v1/charging-rates/:id', ({ params }) => {
      const id = String(params.id);
      charging.rateDeletes.push(id);
      const at = charging.rates.findIndex((r) => r.id === id);
      if (at < 0) return err(404, 'not_found', 'Rate not found.');
      charging.rates.splice(at, 1);
      return new HttpResponse(null, { status: 204 });
    }),
  );
}

export interface Traced {
  method: string;
  host: string;
  path: string;
  search: string;
  /** The text of the body once it has been read (writes only). */
  body: string | null;
}

/** Records every request the app makes, to any host, so a test can fail on one that is not the API's. */
export function traceRequests(): Traced[] {
  const out: Traced[] = [];
  server.events.on('request:start', ({ request }) => {
    const u = new URL(request.url);
    const t: Traced = {
      method: request.method,
      host: u.host,
      path: u.pathname,
      search: u.search,
      body: null,
    };
    out.push(t);
    if (request.method !== 'GET' && request.method !== 'HEAD') {
      void request
        .clone()
        .text()
        .then((x) => {
          t.body = x;
        });
    }
  });
  return out;
}

export const stopTracing = () => server.events.removeAllListeners();

/** The calls that are about charge sessions or rates. */
export const homeCharging = (t: Traced[]) =>
  t.filter((x) => /\/api\/v1\/(charge-sessions|charging-rates)/.test(x.path));

/** Everything the page left on this device: IndexedDB, local and session storage, cookies, the URL. */
export async function storageDump(): Promise<string> {
  const db = await getDb();
  return JSON.stringify({
    cache: await db.getAll('cache'),
    queue: await db.getAll('queue'),
    meta: await db.getAll('meta'),
    local: { ...localStorage },
    session: { ...sessionStorage },
    cookie: document.cookie,
    href: window.location.href,
  });
}
