/**
 * Display and input helpers for home charging (FR-13). Energy is integer Wh, distance integer km,
 * efficiency integer Wh per 100 km, rates integer hundredths of a sen per kWh. Every conversion
 * here uses integer arithmetic, never floating point. Money goes through lib/money.ts.
 */

export const MIN_RATE_CENTISEN = 1; // 0.01 sen per kWh
export const MAX_RATE_CENTISEN = 100_000; // 1,000.00 sen per kWh, RM 10.00

/** 1234567 -> "1,234,567". */
export const groupDigits = (n: number) => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ',');

/** Watt-hours as kWh with exactly 3 decimals: 87424 -> "87.424 kWh". */
export function formatKwh3(wh: number): string {
  return `${groupDigits(Math.floor(wh / 1000))}.${String(wh % 1000).padStart(3, '0')} kWh`;
}

/** Wh per 100 km as kWh per 100 km to 1 decimal, half up: 20238 -> "20.2", 20501 -> "20.5". */
export function formatKwhPer100Km(whPer100Km: number): string {
  const tenths = Math.floor((whPer100Km + 50) / 100);
  return `${groupDigits(Math.floor(tenths / 10))}.${String(tenths % 10)}`;
}

/** Hundredths of a sen per kWh: 3000 -> "30.00 sen per kWh". */
export function formatRate(centisen: number): string {
  return `${groupDigits(Math.floor(centisen / 100))}.${String(centisen % 100).padStart(2, '0')} sen per kWh`;
}

export type RateParse = { ok: true; centisen: number } | { ok: false; error: string };

/**
 * The owner types sen per kWh, with up to 2 decimals ("30", "31.5", "0.01"). It becomes whole
 * hundredths of a sen, from 1 to 100,000 (0.01 to 1,000.00 sen). Nothing else is accepted: no sign,
 * no comma, no unit, no third decimal.
 */
export function parseSenPerKwh(input: string): RateParse {
  const s = input.trim();
  if (s === '')
    return { ok: false, error: 'Enter the rate in sen per kWh, for example 30 or 31.5.' };
  const m = /^(\d+)(?:\.(\d{1,2}))?$/.exec(s);
  if (!m) {
    return {
      ok: false,
      error: 'Enter sen per kWh as a number with at most 2 decimals, for example 30 or 31.5.',
    };
  }
  const whole = (m[1] ?? '').replace(/^0+(?=\d)/, '');
  const tooLarge = {
    ok: false,
    error: 'The rate can be at most 1000 sen per kWh (RM 10.00).',
  } as const;
  if (whole.length > 4) return tooLarge;
  const centisen = Number(whole) * 100 + Number((m[2] ?? '').padEnd(2, '0'));
  if (centisen < MIN_RATE_CENTISEN) {
    return { ok: false, error: 'The rate must be more than 0 sen per kWh.' };
  }
  if (centisen > MAX_RATE_CENTISEN) return tooLarge;
  return { ok: true, centisen };
}

/** "2026-12" -> "December 2026". */
export function monthLabel(month: string): string {
  const [y, m] = month.split('-').map(Number);
  if (y === undefined || m === undefined) return month;
  return new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString('en-GB', {
    month: 'long',
    year: 'numeric',
    timeZone: 'UTC',
  });
}
