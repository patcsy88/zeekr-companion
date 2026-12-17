/**
 * Row rules for a ChargerSync CSV export (AC-111, AC-112). Pure: no library, no network, no
 * storage, no floating point for times or energy, and nothing here reads the machine's time zone
 * (every calendar step uses the UTC methods), so the result is the same on any device.
 *
 * Formats come from one real row (owner-pasted, 2026-12-17): `D/M/YYYY H:mm` in Asia/Kuala_Lumpur
 * time, `87.424kWh`, and `16h47min43s`. Cost is never read. Duration is read for one check only.
 */
import { MAX_ENERGY_WH } from './energy';

export type Result<T> = { ok: true; value: T } | { ok: false; reason: string };

const fail = (reason: string): { ok: false; reason: string } => ({ ok: false, reason });

/** Malaysia is UTC+8 all year (no daylight saving). */
const KL_OFFSET_MS = 8 * 60 * 60 * 1000;
/** The API refuses times before this (contract: from 2000-01-01). */
export const MIN_STARTED_AT_MS = Date.UTC(2000, 0, 1);
/** The API refuses times more than 5 minutes after its own clock (contract, Q8). */
export const FUTURE_ALLOWANCE_MS = 5 * 60 * 1000;
/** A row whose start-to-end time differs from Duration by more than this is rejected. */
export const DURATION_TOLERANCE_SECONDS = 60;

const TIME_RE = /^(\d{1,2})\/(\d{1,2})\/(\d{4}) (\d{1,2}):(\d{2})$/;
const DAYS_IN_MONTH = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31] as const;

function daysInMonth(year: number, month: number): number {
  const leap = (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
  if (month === 2 && leap) return 29;
  return DAYS_IN_MONTH[month - 1] ?? 0;
}

/**
 * `D/M/YYYY H:mm` as Kuala Lumpur local time, returned as a UTC instant in whole milliseconds, or
 * null when the text is not that format or is not a real time (month 13, 31/11, 29/2 in a common
 * year, hour 24, minute 60).
 */
export function parseKlLocalTime(text: string): number | null {
  const m = TIME_RE.exec(text);
  if (!m) return null;
  const day = Number(m[1]);
  const month = Number(m[2]);
  const year = Number(m[3]);
  const hour = Number(m[4]);
  const minute = Number(m[5]);
  if (month < 1 || month > 12 || day < 1 || day > daysInMonth(year, month)) return null;
  if (hour > 23 || minute > 59) return null;
  const d = new Date(0);
  d.setUTCFullYear(year, month - 1, day);
  d.setUTCHours(hour, minute, 0, 0);
  return d.getTime() - KL_OFFSET_MS;
}

/** `2026-12-11T06:30:00Z`, the form the API takes. */
export function toUtcIso(ms: number): string {
  return `${new Date(ms).toISOString().slice(0, 19)}Z`;
}

const ENERGY_RE = /^(\d+)(?:\.(\d{1,3}))?kWh$/;

/** `<number>kWh`, at most 3 decimals, to integer Wh without floating point. Range 1 to 1,000,000 Wh. */
export function parseCsvEnergy(text: string): Result<number> {
  if (text === '') return fail('Energy missing');
  const m = ENERGY_RE.exec(text);
  if (!m) return fail('Energy not understood');
  const whole = (m[1] ?? '').replace(/^0+(?=\d)/, '');
  const outOfRange = fail('Energy out of range (0.001 to 1000 kWh)');
  if (whole.length > 4) return outOfRange; // 10,000 kWh and up: far past the limit, and keeps the sum exact
  const wh = Number(whole) * 1000 + Number((m[2] ?? '').padEnd(3, '0'));
  if (wh < 1 || wh > MAX_ENERGY_WH) return outOfRange;
  return { ok: true, value: wh };
}

const DURATION_RE = /^(?:(\d{1,6})h)?(?:(\d{1,6})min)?(?:(\d{1,6})s)?$/;

/** `16h47min43s`: hours, minutes and seconds in that order, each optional, at least one present. */
export function parseDurationSeconds(text: string): number | null {
  const m = DURATION_RE.exec(text);
  if (!m || (m[1] === undefined && m[2] === undefined && m[3] === undefined)) return null;
  return Number(m[1] ?? 0) * 3600 + Number(m[2] ?? 0) * 60 + Number(m[3] ?? 0);
}

export interface ValidRow {
  serial: string;
  startedAt: string;
  endedAt: string;
  energyWh: number;
}

export type RowResult = { ok: true; row: ValidRow } | { ok: false; serial: string; reason: string };

export const COLUMN_COUNT = 6;

/**
 * Checks one data row (Charger SN, Start Time, End Time, Energy, Duration, Cost) and returns the
 * session or the first reason it is refused. `nowMs` is the browser clock, passed in so tests are
 * deterministic. Duration and Cost are not part of the result.
 */
export function validateCsvRow(cells: readonly string[], nowMs: number): RowResult {
  const serial = (cells[0] ?? '').trim();
  const refuse = (reason: string): RowResult => ({ ok: false, serial, reason });
  if (cells.length !== COLUMN_COUNT) {
    return refuse(`Expected ${String(COLUMN_COUNT)} columns, found ${String(cells.length)}`);
  }
  const start = (cells[1] ?? '').trim();
  const end = (cells[2] ?? '').trim();
  const energy = (cells[3] ?? '').trim();
  const duration = (cells[4] ?? '').trim();

  if (start === '') return refuse('Start Time missing');
  const startedMs = parseKlLocalTime(start);
  if (startedMs === null) return refuse('Start Time not understood');
  if (end === '') return refuse('End Time missing');
  const endedMs = parseKlLocalTime(end);
  if (endedMs === null) return refuse('End Time not understood');
  if (endedMs < startedMs) return refuse('End Time is before Start Time');
  if (startedMs < MIN_STARTED_AT_MS) return refuse('Start Time is before the year 2000');
  if (endedMs > nowMs + FUTURE_ALLOWANCE_MS) return refuse('End Time is in the future');

  const wh = parseCsvEnergy(energy);
  if (!wh.ok) return refuse(wh.reason);

  const durationSeconds = parseDurationSeconds(duration);
  if (durationSeconds === null) return refuse('Duration not understood');
  const spanSeconds = (endedMs - startedMs) / 1000; // both are whole minutes: an exact integer
  if (Math.abs(spanSeconds - durationSeconds) > DURATION_TOLERANCE_SECONDS) {
    return refuse('Duration does not match');
  }

  return {
    ok: true,
    row: {
      serial,
      startedAt: toUtcIso(startedMs),
      endedAt: toUtcIso(endedMs),
      energyWh: wh.value,
    },
  };
}
