/**
 * Made-up ChargerSync exports for the Home charging specs (FR-13). Every serial number here is
 * invented: nothing comes from a real charger, and no real session or rate is used.
 *
 * Times are written the way ChargerSync writes them (`D/M/YYYY H:mm`, Kuala Lumpur time). The UTC
 * instants beside them were worked out by hand (KL is UTC+8, no daylight saving), so a spec can
 * check what the app stored against a figure that does not come from the app's own conversion.
 */

export const HEADER = 'Charger SN,Start Time,End Time,Energy,Duration,Cost';
export const SERIAL_A = 'FAKE-SN-AAAA1111';
export const SERIAL_B = 'FAKE-SN-BBBB2222';

export interface Session {
  startKl: string;
  endKl: string;
  /** `16h47min43s`, as the file writes it. */
  duration: string;
  /** Energy in kWh with 3 decimals, as the file writes it (without the unit). */
  kwh: string;
  /** The same start and end as UTC instants. */
  startUtc: string;
  endUtc: string;
  /** The same energy in whole Wh. */
  wh: number;
}

/** October 2026 in Kuala Lumpur. */
export const S1: Session = {
  startKl: '5/10/2026 20:00',
  endKl: '5/10/2026 22:30',
  duration: '2h30min0s',
  kwh: '10.000',
  startUtc: '2026-10-05T12:00:00Z',
  endUtc: '2026-10-05T14:30:00Z',
  wh: 10_000,
};
/** October 2026, and it ends after midnight (21 October). */
export const S2: Session = {
  startKl: '20/10/2026 21:15',
  endKl: '21/10/2026 1:45',
  duration: '4h30min0s',
  kwh: '20.500',
  startUtc: '2026-10-20T13:15:00Z',
  endUtc: '2026-10-20T17:45:00Z',
  wh: 20_500,
};
/** November 2026. */
export const S3: Session = {
  startKl: '3/11/2026 19:00',
  endKl: '3/11/2026 20:00',
  duration: '1h0min0s',
  kwh: '7.250',
  startUtc: '2026-11-03T11:00:00Z',
  endUtc: '2026-11-03T12:00:00Z',
  wh: 7_250,
};
/**
 * 01:00 on 1 November in Kuala Lumpur, which is still 31 October in UTC. It belongs to November,
 * and a rate that starts on 1 November applies to it.
 */
export const S4: Session = {
  startKl: '1/11/2026 1:00',
  endKl: '1/11/2026 3:00',
  duration: '2h0min0s',
  kwh: '12.000',
  startUtc: '2026-10-31T17:00:00Z',
  endUtc: '2026-10-31T19:00:00Z',
  wh: 12_000,
};
/** A fifth session, not in the base file. */
export const S5: Session = {
  startKl: '12/11/2026 18:00',
  endKl: '12/11/2026 19:00',
  duration: '1h0min0s',
  kwh: '5.000',
  startUtc: '2026-11-12T10:00:00Z',
  endUtc: '2026-11-12T11:00:00Z',
  wh: 5_000,
};

/** The four good sessions of the base file, in file order. */
export const BASE: readonly Session[] = [S1, S2, S3, S4];

export const row = (serial: string, s: Session): string =>
  [serial, s.startKl, s.endKl, `${s.kwh}kWh`, s.duration, 'RM3.00'].join(',');

/** Rows the app must reject, each with the reason it gives (AC-112). */
export const BAD = {
  /** 31 February. */
  startNotReal: [SERIAL_A, '31/2/2026 10:00', '31/2/2026 11:00', '5.000kWh', '1h0min0s', 'RM1'],
  energyNotNumber: [SERIAL_A, '6/10/2026 10:00', '6/10/2026 11:00', 'abc', '1h0min0s', 'RM1'],
  /** One hour between start and end, but the Duration column says three. */
  durationMismatch: [SERIAL_A, '7/10/2026 10:00', '7/10/2026 11:00', '5.000kWh', '3h0min0s', 'RM1'],
} as const;

/** CRLF line endings, as a spreadsheet export often has (AC-124). */
export const csv = (...lines: readonly string[]): string =>
  `${[HEADER, ...lines].join('\r\n')}\r\n`;

/**
 * The base file: four good sessions (spreadsheet rows 2 to 5) and three rejected rows (6 to 8).
 */
export const BASE_CSV = csv(
  ...BASE.map((s) => row(SERIAL_A, s)),
  BAD.startNotReal.join(','),
  BAD.energyNotNumber.join(','),
  BAD.durationMismatch.join(','),
);
