/**
 * The import side of home charging (AC-110, AC-113 to AC-115): the label, the preview against the
 * sessions already stored, the batches, and the one-after-another sending. The only thing sent to the
 * API for a session is its start, its end and its energy: the serial number is never part of a
 * batch, and nothing here stores or logs anything.
 */
import { ApiError } from '../api/client';
import { describeError } from '../api/errors';
import type {
  ChargeSessionChanged,
  ChargeSessionImport,
  ChargeSessionImportResult,
  ChargeSessionPage,
} from '../api/types';
import type { CsvSession } from './chargerCsv';

export const DEFAULT_LABEL = 'Home';
export const MAX_LABEL_CHARS = 40;
/** The most sessions in one request (contract: 1 to 200). */
export const MAX_BATCH_SESSIONS = 200;
/** A request body must stay under this many bytes (contract: 64 KiB). */
export const MAX_BODY_BYTES = 64 * 1024;
/** The largest page the sessions list gives (contract: 1 to 100). */
export const STORED_PAGE_LIMIT = 100;

/** The last four characters of a serial: the only part of it the app shows. */
export const lastFour = (serial: string) => serial.slice(-4);

export type LabelParse = { ok: true; label: string } | { ok: false; error: string };

/** 1 to 40 characters after trimming, counted as the server counts them (code points). */
export function parseLabel(input: string): LabelParse {
  const label = input.trim();
  const length = Array.from(label).length;
  if (length < 1) return { ok: false, error: 'Enter a label for this charger, for example Home.' };
  if (length > MAX_LABEL_CHARS) {
    return { ok: false, error: `The label can be at most ${String(MAX_LABEL_CHARS)} characters.` };
  }
  return { ok: true, label };
}

/**
 * How each serial is named in the picker: the last four characters only. Two serials that end the
 * same way are told apart by their order in the file, never by more of the number.
 */
export function serialLabels(serials: readonly string[]): string[] {
  const endings = serials.map(lastFour);
  return serials.map((serial, i) => {
    if (serial === '') return 'Charger with no serial number';
    const same = endings.filter((e) => e === endings[i]);
    const order = endings.slice(0, i + 1).filter((e) => e === endings[i]).length;
    const suffix = same.length > 1 ? ` (${String(order)} of ${String(same.length)})` : '';
    return `Charger ending ${endings[i] ?? ''}${suffix}`;
  });
}

// ---- Preview: new, already imported, changed ----

export interface StoredEntry {
  endedMs: number;
  energyWh: number;
}

/** What is stored for a session already imported, by label and start instant. */
export type StoredIndex = Map<string, StoredEntry>;

const keyOf = (label: string, startedMs: number) => `${label}\u0000${String(startedMs)}`;

/**
 * Reads the stored sessions, newest first, page by page, until a page reaches back past the
 * earliest start in the file. These are plain GET requests of the sessions list: nothing from the
 * file is in them.
 */
export async function loadStoredIndex(
  earliestStartMs: number,
  fetchPage: (cursor: string | null) => Promise<ChargeSessionPage>,
): Promise<StoredIndex> {
  const index: StoredIndex = new Map();
  let cursor: string | null = null;
  for (;;) {
    const page = await fetchPage(cursor);
    for (const s of page.items) {
      index.set(keyOf(s.charger_label, Date.parse(s.started_at)), {
        endedMs: Date.parse(s.ended_at),
        energyWh: s.energy_wh,
      });
    }
    const oldest = page.items[page.items.length - 1];
    if (page.next_cursor === null || oldest === undefined) return index;
    if (Date.parse(oldest.started_at) < earliestStartMs) return index;
    cursor = page.next_cursor;
  }
}

export type ImportRow = Pick<CsvSession, 'row' | 'startedAt' | 'endedAt' | 'energyWh'>;
export type RowStatus = 'new' | 'same' | 'different';

export interface Preview {
  /** One status per row, in the order of the rows given. */
  statuses: RowStatus[];
  counts: Record<RowStatus, number>;
}

/**
 * A row is identified by the label and its start time (AC-114). It is new when nothing is stored
 * under that identity, the same when the end and energy match, and different when they do not (the
 * server keeps the stored values and reports the row as changed).
 */
export function previewRows(
  label: string,
  rows: readonly ImportRow[],
  stored: StoredIndex,
): Preview {
  const counts: Record<RowStatus, number> = { new: 0, same: 0, different: 0 };
  const statuses = rows.map((r): RowStatus => {
    const found = stored.get(keyOf(label, Date.parse(r.startedAt)));
    const status =
      found === undefined
        ? 'new'
        : found.endedMs === Date.parse(r.endedAt) && found.energyWh === r.energyWh
          ? 'same'
          : 'different';
    counts[status] += 1;
    return status;
  });
  return { statuses, counts };
}

// ---- Batches ----

export interface Batch {
  body: ChargeSessionImport;
  /** The file row of each session, so a refused row can be named. */
  rows: number[];
}

const encoder = new TextEncoder();
const byteLength = (text: string) => encoder.encode(text).length;

/**
 * Splits the rows into requests of at most `maxSessions` sessions whose JSON body is under
 * `maxBytes` bytes, keeping the file order. The sizes are those of the body that is sent.
 */
export function planBatches(
  label: string,
  rows: readonly ImportRow[],
  maxSessions = MAX_BATCH_SESSIONS,
  maxBytes = MAX_BODY_BYTES,
): Batch[] {
  const batches: Batch[] = [];
  const empty = byteLength(JSON.stringify({ charger_label: label, sessions: [] }));
  let current: Batch | null = null;
  let size = empty;
  for (const r of rows) {
    const session = { started_at: r.startedAt, ended_at: r.endedAt, energy_wh: r.energyWh };
    const bytes = byteLength(JSON.stringify(session));
    // A session after the first also costs the comma before it.
    if (current === null || current.rows.length >= maxSessions || size + bytes + 1 >= maxBytes) {
      current = { body: { charger_label: label, sessions: [] }, rows: [] };
      batches.push(current);
      size = empty;
    }
    size += bytes + (current.rows.length > 0 ? 1 : 0);
    current.body.sessions.push(session);
    current.rows.push(r.row);
  }
  return batches;
}

export interface ImportTotals {
  created: number;
  unchanged: number;
  changed: ChargeSessionChanged[];
  withoutOdometer: number;
}

export type ImportOutcome =
  | { ok: true; totals: ImportTotals; batches: number }
  | {
      ok: false;
      /** What the batches before the failed one saved. */
      totals: ImportTotals;
      batchesDone: number;
      batchesTotal: number;
      /** The file rows of the batch that failed. */
      failedRows: number[];
      /** The reason; null when the caller stopped the import. */
      error: unknown;
    };

/**
 * Sends the batches one after another and adds up the answers (AC-115). The first failure stops
 * the run: the earlier batches stay saved, and running the same import again finishes it because
 * the server treats a session it already has as unchanged.
 */
export async function runImport(
  batches: readonly Batch[],
  send: (body: ChargeSessionImport) => Promise<ChargeSessionImportResult>,
  shouldStop: () => boolean,
  onProgress: (done: number, total: number) => void,
): Promise<ImportOutcome> {
  const totals: ImportTotals = { created: 0, unchanged: 0, changed: [], withoutOdometer: 0 };
  for (const [done, batch] of batches.entries()) {
    const stopped = (error: unknown): ImportOutcome => ({
      ok: false,
      totals,
      batchesDone: done,
      batchesTotal: batches.length,
      failedRows: batch.rows,
      error,
    });
    if (shouldStop()) return stopped(null);
    onProgress(done, batches.length);
    try {
      const r = await send(batch.body);
      totals.created += r.created;
      totals.unchanged += r.unchanged;
      totals.changed.push(...r.changed);
      totals.withoutOdometer += r.without_odometer;
    } catch (error) {
      return stopped(error);
    }
  }
  onProgress(batches.length, batches.length);
  return { ok: true, totals, batches: batches.length };
}

const ROW_FIELD = /^sessions\[(\d+)\](?:\.(.+))?$/;

/**
 * Words for a failed batch. A refused row is named by its place in the file: the server says
 * `sessions[3].energy_wh`, and the fourth session of the batch is, say, row 57 of the file.
 */
export function describeImportFailure(
  error: unknown,
  failedRows: readonly number[],
): { message: string; details: string[] } {
  const message = describeError(error);
  if (!(error instanceof ApiError) || error.status !== 400) return { message, details: [] };
  const details = error.details.map((d) => {
    const m = ROW_FIELD.exec(d.field);
    const row = m ? failedRows[Number(m[1])] : undefined;
    if (!m || row === undefined) return `${d.field}: ${d.issue}`;
    return `Row ${String(row)}${m[2] ? `, ${m[2]}` : ''}: ${d.issue}`;
  });
  return { message, details };
}
