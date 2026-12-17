import { afterEach, describe, expect, it } from 'vitest';
import { CSV_HEADER, parseChargerCsv } from '../src/lib/chargerCsv';
import { lastFour } from '../src/lib/chargerImport';
import { parseCsvEnergy, parseDurationSeconds, parseKlLocalTime } from '../src/lib/chargerCsvRow';

const HEADER = CSV_HEADER.join(',');
const SN = 'SN-TEST-1234';
/** The contract's sample row: 16 h 48 min start to end, Duration 16h47min43s (17 s apart). */
const SAMPLE = `${SN},11/12/2026 14:30,12/12/2026 7:18,87.424kWh,16h47min43s,12.30`;
const NOW = Date.UTC(2026, 11, 17, 12, 0, 0);

function parse(text: string, now = NOW) {
  const r = parseChargerCsv(text, now);
  if (!r.ok) throw new Error(`refused: ${r.message}`);
  return r;
}

/** One row of the given start (D/M/YYYY H:mm), end, energy text and Duration. */
const row = (start: string, end: string, energy: string, duration: string, sn = SN) =>
  `${sn},${start},${end},${energy},${duration},0.00`;

function reasonOf(line: string): string | undefined {
  return parse(`${HEADER}\n${line}`).rejected[0]?.reason;
}

describe('AC-112: the sample row', () => {
  it('converts Kuala Lumpur local time to UTC and kWh to integer Wh', () => {
    const r = parse(`${HEADER}\n${SAMPLE}\n`);
    expect(r.rejected).toEqual([]);
    expect(r.sessions).toEqual([
      {
        row: 2,
        serial: SN,
        startedAt: '2026-12-11T06:30:00Z',
        endedAt: '2026-12-11T23:18:00Z',
        energyWh: 87424,
      },
    ]);
  });

  it('never keeps Duration or Cost', () => {
    const [s] = parse(`${HEADER}\n${SAMPLE}`).sessions;
    expect(Object.keys(s ?? {}).sort()).toEqual([
      'endedAt',
      'energyWh',
      'row',
      'serial',
      'startedAt',
    ]);
    expect(JSON.stringify(s)).not.toMatch(/16h|12\.30/);
  });
});

describe('AC-112: Duration check', () => {
  const start = '11/12/2026 14:30';
  const end = '12/12/2026 7:18'; // 16 h 48 min 00 s later
  const lineFor = (duration: string) => row(start, end, '87.424kWh', duration);

  it.each([
    ['16h47min43s', 'the sample, 17 s apart'],
    ['16h47min0s', 'exactly 60 s shorter'],
    ['16h49min0s', 'exactly 60 s longer'],
    ['16h48min0s', 'exact'],
    ['1008min', 'minutes only'],
    ['60480s', 'seconds only'],
  ])('accepts %s (%s)', (duration) => {
    const r = parse(`${HEADER}\n${lineFor(duration)}`);
    expect(r.rejected).toEqual([]);
    expect(r.sessions).toHaveLength(1);
  });

  it('rejects 61 s apart with "Duration does not match"', () => {
    expect(reasonOf(lineFor('16h46min59s'))).toBe('Duration does not match');
    expect(reasonOf(lineFor('16h49min1s'))).toBe('Duration does not match');
  });

  it('rejects a month-first file read day first (29 days apart)', () => {
    const line = row('12/11/2026 14:30', '12/12/2026 7:18', '87.424kWh', '16h47min43s');
    expect(reasonOf(line)).toBe('Duration does not match');
  });

  it.each([
    '',
    'abc',
    '16:47:43',
    '16h 47min',
    '47min16h',
    '16H47MIN43S',
    '16h47',
    '-5s',
    '1.5h',
    'h',
  ])('rejects the unreadable Duration "%s" with "Duration not understood"', (duration) => {
    expect(reasonOf(lineFor(duration))).toBe('Duration not understood');
  });

  it('reads each unit as optional but needs at least one', () => {
    expect(parseDurationSeconds('16h47min43s')).toBe(60463);
    expect(parseDurationSeconds('2h')).toBe(7200);
    expect(parseDurationSeconds('5min')).toBe(300);
    expect(parseDurationSeconds('0s')).toBe(0);
    expect(parseDurationSeconds('1h5s')).toBe(3605);
    expect(parseDurationSeconds('')).toBeNull();
  });
});

describe('AC-112: times', () => {
  it('reads day first, 24-hour, 1 or 2 digit day, month and hour', () => {
    // 1/2/2026 is 1 February, not 2 January.
    expect(parseKlLocalTime('1/2/2026 0:00')).toBe(Date.UTC(2026, 1, 1, 0, 0) - 8 * 3_600_000);
    expect(parseKlLocalTime('01/02/2026 07:05')).toBe(Date.UTC(2026, 1, 1, 7, 5) - 8 * 3_600_000);
    expect(parseKlLocalTime('31/12/2026 23:59')).toBe(Date.UTC(2026, 11, 31, 15, 59));
  });

  it.each([
    ['month above 12', '1/13/2026 10:00'],
    ['month 0', '1/0/2026 10:00'],
    ['day 0', '0/1/2026 10:00'],
    ['31 November', '31/11/2026 10:00'],
    ['31 April', '31/4/2026 10:00'],
    ['32 January', '32/1/2026 10:00'],
    ['29 Feb in a common year', '29/2/2027 10:00'],
    ['29 Feb 2100 (century, not leap)', '29/2/2100 10:00'],
    ['hour 24', '1/1/2026 24:00'],
    ['minute 60', '1/1/2026 10:60'],
    ['1-digit minute', '1/1/2026 10:5'],
    ['2-digit year', '1/1/26 10:00'],
    ['5-digit year', '1/1/20266 10:00'],
    ['seconds', '1/1/2026 10:00:00'],
    ['ISO order', '2026-01-01 10:00'],
    ['two spaces', '1/1/2026  10:00'],
    ['no time', '1/1/2026'],
    ['AM/PM', '1/1/2026 10:00 PM'],
  ])('refuses %s', (_name, text) => {
    expect(parseKlLocalTime(text)).toBeNull();
  });

  it('accepts 29 Feb in leap years, including 2000 and 2028', () => {
    expect(parseKlLocalTime('29/2/2028 10:00')).not.toBeNull();
    expect(parseKlLocalTime('29/2/2000 10:00')).not.toBeNull();
  });

  it('gives the row reasons for missing, unreadable and reversed times', () => {
    expect(reasonOf(row('', '12/12/2026 7:18', '1kWh', '1s'))).toBe('Start Time missing');
    expect(reasonOf(row('13/13/2026 1:00', '12/12/2026 7:18', '1kWh', '1s'))).toBe(
      'Start Time not understood',
    );
    expect(reasonOf(row('11/12/2026 14:30', '', '1kWh', '1s'))).toBe('End Time missing');
    expect(reasonOf(row('11/12/2026 14:30', '31/11/2026 1:00', '1kWh', '1s'))).toBe(
      'End Time not understood',
    );
    expect(reasonOf(row('12/12/2026 7:18', '11/12/2026 14:30', '1kWh', '16h48min0s'))).toBe(
      'End Time is before Start Time',
    );
  });

  it('accepts an end equal to the start', () => {
    const r = parse(`${HEADER}\n${row('1/1/2026 10:00', '1/1/2026 10:00', '1kWh', '0s')}`);
    expect(r.sessions).toHaveLength(1);
  });

  it('refuses a start before 2000-01-01 UTC and accepts the first minute after it', () => {
    // 2000-01-01 07:59 in Kuala Lumpur is 1999-12-31 23:59 UTC.
    const before = row('1/1/2000 7:59', '1/1/2000 8:30', '1kWh', '31min0s');
    expect(reasonOf(before)).toBe('Start Time is before the year 2000');
    const at = row('1/1/2000 8:00', '1/1/2000 8:30', '1kWh', '30min0s');
    expect(parse(`${HEADER}\n${at}`).sessions[0]?.startedAt).toBe('2000-01-01T00:00:00Z');
    expect(reasonOf(row('1/1/1999 8:00', '1/1/1999 8:30', '1kWh', '30min0s'))).toBe(
      'Start Time is before the year 2000',
    );
  });

  it('refuses an end more than 5 minutes after the clock and accepts exactly 5', () => {
    const now = Date.UTC(2026, 11, 17, 4, 0, 0); // 12:00 in Kuala Lumpur
    const at5 = row('17/12/2026 11:00', '17/12/2026 12:05', '1kWh', '65min0s');
    expect(parse(`${HEADER}\n${at5}`, now).sessions).toHaveLength(1);
    const at6 = row('17/12/2026 11:00', '17/12/2026 12:06', '1kWh', '66min0s');
    expect(parse(`${HEADER}\n${at6}`, now).rejected[0]?.reason).toBe('End Time is in the future');
  });
});

describe('AC-112: energy', () => {
  it.each([
    ['87.424kWh', 87424],
    ['87kWh', 87000],
    ['0.001kWh', 1],
    ['1000.000kWh', 1_000_000],
    ['1000kWh', 1_000_000],
    ['0.5kWh', 500],
    ['007.5kWh', 7500],
    ['12.34kWh', 12340],
  ])('converts %s to %d Wh', (text, wh) => {
    expect(parseCsvEnergy(text)).toEqual({ ok: true, value: wh });
  });

  it.each([
    ['0.000kWh', 'Energy out of range (0.001 to 1000 kWh)'],
    ['0kWh', 'Energy out of range (0.001 to 1000 kWh)'],
    ['1000.001kWh', 'Energy out of range (0.001 to 1000 kWh)'],
    ['99999kWh', 'Energy out of range (0.001 to 1000 kWh)'],
    ['', 'Energy missing'],
    ['87.424', 'Energy not understood'],
    ['87.424Wh', 'Energy not understood'],
    ['87.424kwh', 'Energy not understood'],
    ['87.424KWH', 'Energy not understood'],
    ['87.424 kWh', 'Energy not understood'],
    ['87,424kWh', 'Energy not understood'],
    ['87,4kWh', 'Energy not understood'],
    ['1,000.000kWh', 'Energy not understood'],
    ['87.4244kWh', 'Energy not understood'],
    ['+5kWh', 'Energy not understood'],
    ['-5kWh', 'Energy not understood'],
    ['1e2kWh', 'Energy not understood'],
    ['.5kWh', 'Energy not understood'],
    ['5.kWh', 'Energy not understood'],
    ['kWh', 'Energy not understood'],
  ])('refuses "%s"', (text, reason) => {
    expect(parseCsvEnergy(text)).toEqual({ ok: false, reason });
  });
});

describe('AC-111: the header', () => {
  it('accepts the exact header, a BOM, and spaces around the names', () => {
    expect(parse(`${HEADER}\n${SAMPLE}`).sessions).toHaveLength(1);
    expect(parse(`\uFEFF${HEADER}\n${SAMPLE}`).sessions).toHaveLength(1);
    const spaced = CSV_HEADER.map((n) => ` ${n} `).join(',');
    expect(parse(`${spaced}\n${SAMPLE}`).sessions).toHaveLength(1);
    const quoted = CSV_HEADER.map((n) => `"${n}"`).join(',');
    expect(parse(`\uFEFF${quoted}\r\n${SAMPLE}\r\n`).sessions).toHaveLength(1);
  });

  it.each([
    ['names in another order', 'Start Time,Charger SN,End Time,Energy,Duration,Cost'],
    ['a renamed column', 'Charger SN,Start Time,End Time,Energy,Duration,Price'],
    ['a different case', 'charger sn,start time,end time,energy,duration,cost'],
    ['a missing column', 'Charger SN,Start Time,End Time,Energy,Duration'],
    ['an extra column', `${HEADER},Card`],
    ['a blank header line', ''],
    ['one column of text', 'hello'],
  ])('refuses %s and shows no rows', (_name, header) => {
    const r = parseChargerCsv(`${header}\n${SAMPLE}\n`, NOW);
    expect(r.ok).toBe(false);
    expect(r).not.toHaveProperty('sessions');
    if (!r.ok)
      expect(r.message).toContain('Charger SN, Start Time, End Time, Energy, Duration, Cost');
  });

  it('refuses a file that does not split on commas, and never guesses the delimiter', () => {
    for (const sep of [';', '\t', '|']) {
      const text = `${CSV_HEADER.join(sep)}\n${SAMPLE.split(',').join(sep)}\n`;
      expect(parseChargerCsv(text, NOW).ok).toBe(false);
    }
  });

  it('refuses an empty file', () => {
    expect(parseChargerCsv('', NOW).ok).toBe(false);
    expect(parseChargerCsv('\uFEFF', NOW).ok).toBe(false);
  });

  it('refuses a file with a quotation mark that is never closed', () => {
    const r = parseChargerCsv(
      `${HEADER}\n${SN},"11/12/2026 14:30,12/12/2026 7:18,1kWh,1s,0\n`,
      NOW,
    );
    expect(r).toEqual({
      ok: false,
      message: 'The file has a quotation mark that is not closed properly.',
    });
  });

  it('accepts a header with no data rows and returns nothing to import', () => {
    expect(parse(`${HEADER}\n`)).toEqual({ ok: true, sessions: [], rejected: [], serials: [] });
  });
});

describe('AC-124: CSV syntax', () => {
  it('accepts quoted fields', () => {
    const line = `"${SN}","11/12/2026 14:30","12/12/2026 7:18","87.424kWh","16h47min43s","12.30"`;
    const r = parse(`${HEADER}\n${line}`);
    expect(r.sessions[0]).toMatchObject({ serial: SN, energyWh: 87424 });
  });

  it('accepts a comma inside a quoted field', () => {
    const line = `${SN},11/12/2026 14:30,12/12/2026 7:18,87.424kWh,16h47min43s,"RM 1,234.50"`;
    const r = parse(`${HEADER}\n${line}`);
    expect(r.rejected).toEqual([]);
    expect(r.sessions).toHaveLength(1);
    const inSerial = `"SN,TEST,1234",11/12/2026 14:30,12/12/2026 7:18,87.424kWh,16h47min43s,0`;
    expect(parse(`${HEADER}\n${inSerial}`).sessions[0]?.serial).toBe('SN,TEST,1234');
  });

  it('accepts a line break inside a quoted field and counts it as one row', () => {
    const first = `${SN},11/12/2026 14:30,12/12/2026 7:18,87.424kWh,16h47min43s,"RM\n12.30"`;
    const second = `${SN},13/12/2026 8:00,13/12/2026 9:00,5kWh,1h0min0s,0`;
    const r = parse(`${HEADER}\n${first}\n${second}\n`);
    expect(r.rejected).toEqual([]);
    expect(r.sessions.map((s) => s.row)).toEqual([2, 3]);
  });

  it('accepts a doubled quotation mark inside a quoted field', () => {
    const line = `"SN ""A"" 1234",11/12/2026 14:30,12/12/2026 7:18,87.424kWh,16h47min43s,0`;
    expect(parse(`${HEADER}\n${line}`).sessions[0]?.serial).toBe('SN "A" 1234');
  });

  it('accepts CRLF line endings, also around a quoted line break', () => {
    const first = `${SN},11/12/2026 14:30,12/12/2026 7:18,87.424kWh,16h47min43s,"a\r\nb"`;
    const second = `${SN},13/12/2026 8:00,13/12/2026 9:00,5kWh,1h0min0s,0`;
    const r = parse(`${HEADER}\r\n${first}\r\n${second}\r\n`);
    expect(r.rejected).toEqual([]);
    expect(r.sessions.map((s) => s.energyWh)).toEqual([87424, 5000]);
  });

  it('accepts a byte order mark', () => {
    const r = parse(`\uFEFF${HEADER}\r\n${SAMPLE}\r\n`);
    expect(r.sessions).toHaveLength(1);
  });

  it('accepts a file with no newline after the last row', () => {
    expect(parse(`${HEADER}\n${SAMPLE}`).sessions).toHaveLength(1);
    expect(parse(`${HEADER}\r\n${SAMPLE}`).sessions).toHaveLength(1);
  });

  it('ignores blank lines but keeps spreadsheet row numbers', () => {
    const second = `${SN},13/12/2026 8:00,13/12/2026 9:00,5kWh,1h0min0s,0`;
    const r = parse(`${HEADER}\n${SAMPLE}\n\n${second}\n\n\n`);
    expect(r.rejected).toEqual([]);
    expect(r.sessions.map((s) => s.row)).toEqual([2, 4]);
  });
});

describe('row problems are reported, not guessed', () => {
  it('rejects a row with the wrong number of columns', () => {
    expect(reasonOf(`${SN},11/12/2026 14:30,12/12/2026 7:18,87.424kWh,16h47min43s`)).toBe(
      'Expected 6 columns, found 5',
    );
    expect(reasonOf(`${SAMPLE},extra`)).toBe('Expected 6 columns, found 7');
  });

  it('lists each rejected row with its number and reason, and imports the rest', () => {
    const good = `${SN},13/12/2026 8:00,13/12/2026 9:00,5kWh,1h0min0s,0`;
    const bad = `${SN},31/11/2026 8:00,13/12/2026 9:00,5kWh,1h0min0s,0`;
    const comma = `${SN},14/12/2026 8:00,14/12/2026 9:00,"5,5kWh",1h0min0s,0`;
    const r = parse(`${HEADER}\n${good}\n${bad}\n${comma}\n`);
    expect(r.sessions.map((s) => s.row)).toEqual([2]);
    expect(r.rejected).toEqual([
      { row: 3, serial: SN, reason: 'Start Time not understood' },
      { row: 4, serial: SN, reason: 'Energy not understood' },
    ]);
  });

  it('keeps the first of two rows that start at the same time and rejects the second', () => {
    const r = parse(`${HEADER}\n${SAMPLE}\n${SAMPLE}\n`);
    expect(r.sessions.map((s) => s.row)).toEqual([2]);
    expect(r.rejected).toEqual([{ row: 3, serial: SN, reason: 'Same start time as row 2' }]);
  });

  it('does not treat the same start on two chargers as a duplicate', () => {
    const other = SAMPLE.replace(SN, 'SN-TEST-5678');
    const r = parse(`${HEADER}\n${SAMPLE}\n${other}\n`);
    expect(r.rejected).toEqual([]);
    expect(r.sessions).toHaveLength(2);
  });
});

describe('AC-113: serials', () => {
  it('lists each serial once, in order, including those only on rejected rows', () => {
    const a = SAMPLE;
    const b = row('10/12/2026 14:30', '10/12/2026 15:30', '5kWh', '1h0min0s', 'SN-TEST-5678');
    const c = row('9/12/2026 14:30', '9/12/2026 15:30', '5kWh', '1h0min0s');
    const d = `SN-TEST-9999,31/11/2026 8:00,13/12/2026 9:00,5kWh,1h0min0s,0`;
    const r = parse(`${HEADER}\n${a}\n${b}\n${c}\n${d}\n`);
    expect(r.serials).toEqual([SN, 'SN-TEST-5678', 'SN-TEST-9999']);
    expect(r.sessions.map((s) => s.serial)).toEqual([SN, 'SN-TEST-5678', SN]);
  });

  it('shows only the last four characters', () => {
    expect(lastFour(SN)).toBe('1234');
    expect(lastFour('AB')).toBe('AB');
    expect(lastFour('')).toBe('');
  });
});

describe('a large file', () => {
  it('reads 2,000 rows, each with its own row number', () => {
    const lines: string[] = [];
    for (let i = 0; i < 2000; i += 1) {
      const d = new Date(Date.UTC(2020, 0, 1 + i));
      const date = `${String(d.getUTCDate())}/${String(d.getUTCMonth() + 1)}/${String(d.getUTCFullYear())}`;
      const energy = `${String(10 + (i % 50))}.${String(i % 1000).padStart(3, '0')}kWh`;
      lines.push(row(`${date} 10:00`, `${date} 11:00`, energy, '1h0min0s'));
    }
    const r = parse(`${HEADER}\r\n${lines.join('\r\n')}\r\n`);
    expect(r.rejected).toEqual([]);
    expect(r.sessions).toHaveLength(2000);
    expect(r.sessions[0]?.row).toBe(2);
    expect(r.sessions[1999]?.row).toBe(2001);
    expect(new Set(r.sessions.map((s) => s.startedAt)).size).toBe(2000);
  });
});

describe('the time zone of the machine does not matter', () => {
  const original = process.env.TZ;
  afterEach(() => {
    if (original === undefined) delete process.env.TZ;
    else process.env.TZ = original;
  });

  it.each(['UTC', 'America/Los_Angeles', 'Pacific/Kiritimati', 'Europe/London'])(
    'gives the same instants under %s',
    (tz) => {
      process.env.TZ = tz;
      // The setting really changed the machine's zone for this test.
      expect(Intl.DateTimeFormat().resolvedOptions().timeZone).toBe(tz);
      const r = parse(
        `${HEADER}\n${SAMPLE}\n${row('29/3/2026 1:30', '29/3/2026 2:30', '1kWh', '1h0min0s')}`,
      );
      expect(r.sessions.map((s) => [s.startedAt, s.endedAt])).toEqual([
        ['2026-12-11T06:30:00Z', '2026-12-11T23:18:00Z'],
        ['2026-03-28T17:30:00Z', '2026-03-28T18:30:00Z'],
      ]);
    },
  );
});
