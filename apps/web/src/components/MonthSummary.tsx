import { Link } from 'react-router-dom';
import type { ChargeSessionMonth } from '../api/types';
import { formatKwh3, formatKwhPer100Km, groupDigits, monthLabel } from '../lib/homeCharging';
import { formatMyr } from '../lib/money';
import { NOTICE, SMALL } from './ListParts';
import { Card } from './ui/card';

/** Every cost on these pages carries this label: it is a figure at the owner's rate, never a bill. */
export const ESTIMATED = 'estimated at your rate';
/** What a cost shows when no rate is in force. */
export const SET_A_RATE = 'set a rate';
const RATE_PAGE = '/energy/charging/rate';

const DL =
  'm-0 grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1 text-sm [&_dd]:m-0 [&_dd]:[overflow-wrap:anywhere] [&_div]:contents [&_dt]:text-muted-foreground';

/** One month of the summary (AC-118 to AC-120): sessions, kWh, estimated cost and efficiency. */
export function MonthSummary({ month: m }: { month: ChargeSessionMonth }) {
  const { status, wh_per_100_km, distance_km, energy_wh, coverage } = m.efficiency;
  // The server sets all four figures together with `ok` and leaves them null otherwise.
  const figure =
    status === 'ok' &&
    wh_per_100_km !== null &&
    distance_km !== null &&
    energy_wh !== null &&
    coverage !== null
      ? { whPer100Km: wh_per_100_km, distanceKm: distance_km, energyWh: energy_wh, coverage }
      : null;
  return (
    <Card render={<li />} data-testid="month-summary" className="gap-2 p-4 [&_p]:my-0">
      <h3 className="m-0 text-base">{monthLabel(m.month)}</h3>
      <dl className={DL}>
        <div>
          <dt>Sessions</dt>
          <dd>{groupDigits(m.sessions)}</dd>
        </div>
        <div>
          <dt>Energy at the wall</dt>
          <dd>{formatKwh3(m.energy_wh)}</dd>
        </div>
        <div>
          <dt>Cost</dt>
          <dd data-testid="month-cost">
            {m.estimated_cost_minor === null ? (
              <Link to={RATE_PAGE}>{SET_A_RATE}</Link>
            ) : (
              <>
                {formatMyr(m.estimated_cost_minor)} <span className={SMALL}>{ESTIMATED}</span>
              </>
            )}
          </dd>
        </div>
        <div>
          <dt>kWh per 100 km</dt>
          <dd data-testid="month-efficiency">
            {figure
              ? `${formatKwhPer100Km(figure.whPer100Km)} at the wall`
              : 'not enough odometer data'}
          </dd>
        </div>
      </dl>
      {m.estimated_cost_minor !== null && m.uncosted_sessions > 0 ? (
        <p className={SMALL} data-testid="uncosted-note">
          Uncosted sessions, with no rate in force on their date and not in this estimate:{' '}
          {groupDigits(m.uncosted_sessions)}.
        </p>
      ) : null}
      {figure ? (
        <>
          <p className={SMALL}>
            Wall-side energy for recorded charging only: {formatKwh3(figure.energyWh)} over{' '}
            {groupDigits(figure.distanceKm)} km, from this month&apos;s first session to the first
            session of the next month that has one.
          </p>
          <p className={SMALL} data-testid="coverage-note">
            Charging expenses dated in the same span:{' '}
            {groupDigits(figure.coverage.charging_expenses)}
            {figure.coverage.charging_expenses > 0
              ? `, with ${formatKwh3(figure.coverage.charging_expenses_energy_wh)} recorded`
              : ''}
            . They are listed, not added to this figure.
          </p>
          {figure.coverage.charging_expenses > 0 ? (
            <div className={NOTICE.warn} data-testid="coverage-warning">
              <p>
                Public charges are not part of this figure. It counts only the charging recorded
                here, so charging you paid for elsewhere is left out. An expense without kWh is not
                counted in the note.
              </p>
            </div>
          ) : null}
        </>
      ) : (
        <p className={SMALL} data-testid="efficiency-hint">
          Needs the odometer at the start of this month&apos;s first session and of the next
          month&apos;s first session, at least 300 km apart. The current month is not ready until a
          later month has a session.
        </p>
      )}
    </Card>
  );
}
