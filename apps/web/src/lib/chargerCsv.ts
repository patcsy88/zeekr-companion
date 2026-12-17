/**
 * Reads a ChargerSync CSV export in the browser (AC-110 to AC-113, AC-124). Nothing here touches
 * the network or storage. The one CSV library (papaparse) only splits the text into records: the
 * delimiter is fixed to a comma (never guessed), and every rule about the header, times, energy and
 * Duration lives in chargerCsvRow.ts.
 */
import Papa from 'papaparse';
import { COLUMN_COUNT, validateCsvRow } from './chargerCsvRow';

/** The header row, exactly, in this order (AC-111). */
export const CSV_HEADER = [
  'Charger SN',
  'Start Time',
  'End Time',
  'Energy',
  'Duration',
  'Cost',
] as const;

const NOT_CHARGERSYNC = `This is not a ChargerSync export. The first row must be exactly: ${CSV_HEADER.join(', ')}, separated by commas.`;

export interface CsvSession {
  /** Spreadsheet row number: the header is row 1, the first data row is row 2. */
  row: number;
  /** The full serial. Kept in memory for grouping only: never sent, stored, logged or shown whole. */
  serial: string;
  startedAt: string;
  endedAt: string;
  energyWh: number;
}

export interface CsvRejected {
  row: number;
  serial: string;
  reason: string;
}

export type CsvParse =
  | { ok: false; message: string }
  | {
      ok: true;
      sessions: CsvSession[];
      rejected: CsvRejected[];
      /** Every distinct serial in the file, in order of first appearance. */
      serials: string[];
    };

/**
 * Parses the text of the file. `nowMs` is the browser clock (a row that ends in the future is
 * refused). A header that is not exactly the six names, or a quote that is not closed, refuses the
 * whole file and returns no rows.
 */
export function parseChargerCsv(text: string, nowMs: number): CsvParse {
  const body = text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
  const parsed = Papa.parse(body, {
    delimiter: ',',
    quoteChar: '"',
    escapeChar: '"',
    header: false,
    dynamicTyping: false,
    skipEmptyLines: false, // blank lines are skipped below so row numbers match a spreadsheet
  });
  if (parsed.errors.some((e) => e.type === 'Quotes')) {
    return { ok: false, message: 'The file has a quotation mark that is not closed properly.' };
  }

  const [header, ...records] = parsed.data;
  const names = (header ?? []).map((c) => c.replace(/^\uFEFF/, '').trim());
  if (names.length !== COLUMN_COUNT || names.some((n, i) => n !== CSV_HEADER[i])) {
    return { ok: false, message: NOT_CHARGERSYNC };
  }

  const sessions: CsvSession[] = [];
  const rejected: CsvRejected[] = [];
  const serials = new Set<string>();
  const firstRowAt = new Map<string, number>();
  records.forEach((cells, i) => {
    if (cells.every((c) => c.trim() === '')) return; // a blank line, such as the one after the last row
    const row = i + 2;
    const result = validateCsvRow(cells, nowMs);
    if (!result.ok) {
      serials.add(result.serial);
      rejected.push({ row, serial: result.serial, reason: result.reason });
      return;
    }
    const { serial, startedAt, endedAt, energyWh } = result.row;
    serials.add(serial);
    // The API refuses a request that holds two sessions with the same start, so only the first is kept.
    const key = `${serial}\u0000${startedAt}`;
    const earlier = firstRowAt.get(key);
    if (earlier !== undefined) {
      rejected.push({ row, serial, reason: `Same start time as row ${String(earlier)}` });
      return;
    }
    firstRowAt.set(key, row);
    sessions.push({ row, serial, startedAt, endedAt, energyWh });
  });
  return { ok: true, sessions, rejected, serials: [...serials] };
}
