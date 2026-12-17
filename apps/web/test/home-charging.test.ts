import { describe, expect, it } from 'vitest';
import {
  formatKwh3,
  formatKwhPer100Km,
  formatRate,
  monthLabel,
  parseSenPerKwh,
} from '../src/lib/homeCharging';
import { formatMyr } from '../src/lib/money';

describe('AC-118: kWh from integer Wh, 3 decimals', () => {
  it.each([
    [87424, '87.424 kWh'],
    [1, '0.001 kWh'],
    [0, '0.000 kWh'],
    [1000, '1.000 kWh'],
    [1_000_000, '1,000.000 kWh'],
    [12_345_678, '12,345.678 kWh'],
    [12_345, '12.345 kWh'],
  ])('%d Wh is %s', (wh, text) => {
    expect(formatKwh3(wh)).toBe(text);
  });
});

describe('AC-120: kWh per 100 km to 1 decimal, half up, from integer Wh', () => {
  // The contract's efficiency vectors, as shown to the owner.
  it.each([
    [21_000, '21.0'], // 420,000 Wh over 2,000 km
    [20_238, '20.2'], // 123,450 Wh over 610 km
    [20_501, '20.5'], // 82,002 Wh over 400 km
    [21_000, '21.0'], // 63,000 Wh over 300 km, the minimum
    [20_549, '20.5'],
    [20_550, '20.6'], // half rounds up
    [20_000, '20.0'],
    [9_950, '10.0'],
    [105_000, '105.0'],
  ])('%d Wh per 100 km is %s', (wh, text) => {
    expect(formatKwhPer100Km(wh)).toBe(text);
  });
});

describe('AC-119: money and rates', () => {
  it.each([
    [370, 'RM 3.70'], // 12,345 Wh at 30.00 sen per kWh
    [1, 'RM 0.01'], // 10 Wh at 50.00 sen per kWh, half up
    [0, 'RM 0.00'], // 9 Wh at 50.00 sen per kWh
    [1_000_000, 'RM 10,000.00'], // 1,000,000 Wh at 1,000.00 sen per kWh
  ])('%d sen is %s', (sen, text) => {
    expect(formatMyr(sen)).toBe(text);
  });

  it('shows a rate in sen per kWh with 2 decimals', () => {
    expect(formatRate(3000)).toBe('30.00 sen per kWh');
    expect(formatRate(1)).toBe('0.01 sen per kWh');
    expect(formatRate(3050)).toBe('30.50 sen per kWh');
    expect(formatRate(100_000)).toBe('1,000.00 sen per kWh');
  });

  it.each([
    ['0.01', 1],
    ['0.1', 10],
    ['1', 100],
    ['30', 3000],
    ['30.5', 3050],
    ['30.50', 3050],
    ['31.25', 3125],
    ['0030', 3000],
    ['999.99', 99_999],
    ['1000', 100_000],
    ['1000.00', 100_000],
    [' 30 ', 3000],
  ])('converts "%s" to %d hundredths of a sen', (text, centisen) => {
    expect(parseSenPerKwh(text)).toEqual({ ok: true, centisen });
  });

  it.each([
    ['', 'Enter the rate'],
    ['0', 'more than 0'],
    ['0.0', 'more than 0'],
    ['0.00', 'more than 0'],
    ['1000.01', 'at most 1000'],
    ['10000', 'at most 1000'],
    ['99999999', 'at most 1000'],
    ['30.001', 'at most 2 decimals'],
    ['30,5', 'at most 2 decimals'],
    ['-30', 'at most 2 decimals'],
    ['+30', 'at most 2 decimals'],
    ['30 sen', 'at most 2 decimals'],
    ['RM 0.30', 'at most 2 decimals'],
    ['1e3', 'at most 2 decimals'],
    ['.5', 'at most 2 decimals'],
    ['5.', 'at most 2 decimals'],
    ['abc', 'at most 2 decimals'],
  ])('refuses "%s"', (text, part) => {
    const r = parseSenPerKwh(text);
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.error).toContain(part);
  });

  it('never loses a hundredth to floating point', () => {
    // 0.07 * 100 is 7.000000000000001 in floating point; the digits are converted as text.
    expect(parseSenPerKwh('0.07')).toEqual({ ok: true, centisen: 7 });
    expect(parseSenPerKwh('1.15')).toEqual({ ok: true, centisen: 115 });
    expect(parseSenPerKwh('4.35')).toEqual({ ok: true, centisen: 435 });
  });
});

describe('month labels', () => {
  it('names a YYYY-MM month', () => {
    expect(monthLabel('2026-12')).toBe('December 2026');
    expect(monthLabel('2026-01')).toBe('January 2026');
  });
});
