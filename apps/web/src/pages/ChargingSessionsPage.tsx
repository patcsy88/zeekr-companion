import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  deleteAllChargeSessions,
  deleteChargeSession,
  getChargeSessionSummary,
  listChargeSessions,
} from '../api/endpoints';
import { ApiError } from '../api/client';
import { describeError } from '../api/errors';
import type { ChargeSession, ChargeSessionSummary } from '../api/types';
import { ConfirmDialog } from '../components/ConfirmDialog';
import { ERROR, ACTIONS, SelectField } from '../components/Field';
import { HomeChargingHeader, NeedsConnection } from '../components/HomeChargingParts';
import { EmptyState, LIST, NOTICE, SMALL } from '../components/ListParts';
import { ESTIMATED, MonthSummary, SET_A_RATE } from '../components/MonthSummary';
import { Skeleton } from '../components/Skeleton';
import { Button } from '../components/ui/button';
import { Card } from '../components/ui/card';
import { useConnectivity, useSession } from '../data/hooks';
import { formatKwh3, formatRate, groupDigits, monthLabel } from '../lib/homeCharging';
import { formatKl } from '../lib/liveVehicle';
import { formatMyr } from '../lib/money';

const PAGE_SIZE = 50;

function SessionItem({ s, onDelete }: { s: ChargeSession; onDelete: () => void }) {
  const when = formatKl(s.started_at);
  return (
    <Card render={<li />} data-testid="charge-session" className="gap-1 p-3 [&_p]:my-0">
      <h3 className="m-0 text-base">{when}</h3>
      <p className="text-sm">
        {formatKwh3(s.energy_wh)} · {s.charger_label}
      </p>
      <p className={SMALL}>Ended {formatKl(s.ended_at)}</p>
      <p className={SMALL}>
        {s.estimated_cost_minor === null || s.rate_centisen_per_kwh === null
          ? `Cost: ${SET_A_RATE}`
          : `Cost: ${formatMyr(s.estimated_cost_minor)} ${ESTIMATED} (${formatRate(s.rate_centisen_per_kwh)})`}
      </p>
      <p className={SMALL}>
        Odometer at the start:{' '}
        {s.odometer_km_at_start === null
          ? 'no reading found'
          : `${groupDigits(s.odometer_km_at_start)} km`}
      </p>
      <div className="mt-1">
        <Button
          variant="destructive-outline"
          size="sm"
          aria-label={`Delete ${when}`}
          onClick={onDelete}
        >
          Delete
        </Button>
      </div>
    </Card>
  );
}

/** The sessions of the home charger, newest first, with the monthly summary (AC-118 to AC-120). Online only. */
export function ChargingSessionsPage() {
  const session = useSession();
  const { online } = useConnectivity();
  const active = session.signedIn && online;
  const [month, setMonth] = useState(''); // '' is every month
  const [summary, setSummary] = useState<ChargeSessionSummary | null>(null);
  const [items, setItems] = useState<ChargeSession[] | null>(null);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reloads, setReloads] = useState(0);
  const [loadingMore, setLoadingMore] = useState(false);
  const [toDelete, setToDelete] = useState<ChargeSession | null>(null);
  const [confirmAll, setConfirmAll] = useState(false);
  const [busy, setBusy] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);

  useEffect(() => {
    if (!active) return;
    let live = true;
    void (async () => {
      try {
        const [s, page] = await Promise.all([
          getChargeSessionSummary(),
          listChargeSessions(PAGE_SIZE, null, month === '' ? null : month),
        ]);
        if (!live) return;
        setSummary(s);
        setItems(page.items);
        setNextCursor(page.next_cursor);
        setError(null);
        // The month the owner chose may have lost its last session to a delete.
        if (month !== '' && !s.months.some((m) => m.month === month)) setMonth('');
      } catch (e) {
        if (live) setError(describeError(e));
      }
    })();
    return () => {
      live = false;
    };
  }, [active, month, reloads]);

  async function loadMore() {
    if (nextCursor === null) return;
    setLoadingMore(true);
    try {
      const page = await listChargeSessions(PAGE_SIZE, nextCursor, month === '' ? null : month);
      setItems((old) => [...(old ?? []), ...page.items]);
      setNextCursor(page.next_cursor);
      setError(null);
    } catch (e) {
      setError(describeError(e));
    } finally {
      setLoadingMore(false);
    }
  }

  async function removeOne() {
    if (toDelete === null) return;
    setBusy(true);
    setDialogError(null);
    try {
      try {
        await deleteChargeSession(toDelete.id);
      } catch (e) {
        // Already gone (deleted on another device): the result is the one the owner asked for.
        if (!(e instanceof ApiError && e.status === 404)) throw e;
      }
      setToDelete(null);
      setNotice('Session deleted.');
      setReloads((n) => n + 1);
    } catch (e) {
      setDialogError(describeError(e));
    } finally {
      setBusy(false);
    }
  }

  async function removeAll() {
    setBusy(true);
    setDialogError(null);
    try {
      const r = await deleteAllChargeSessions();
      setConfirmAll(false);
      setNotice(`Deleted ${groupDigits(r.deleted)} ${r.deleted === 1 ? 'session' : 'sessions'}.`);
      setReloads((n) => n + 1);
    } catch (e) {
      setDialogError(describeError(e));
    } finally {
      setBusy(false);
    }
  }

  const months = summary?.months ?? [];
  const total = months.reduce((n, m) => n + m.sessions, 0);
  const shown = month === '' ? months : months.filter((m) => m.month === month);

  return (
    <section aria-labelledby="charging-title">
      <HomeChargingHeader id="charging-title" title="Home charging" />
      {!active ? (
        <NeedsConnection />
      ) : (
        <>
          <p className={SMALL}>
            Sessions imported from your home charger&apos;s CSV export. A cost is an estimate at the
            rate you set, never a bill.
          </p>
          {error ? (
            <p role="alert" className={ERROR}>
              {error}
            </p>
          ) : null}
          {notice ? (
            <p role="status" className={NOTICE.info} data-testid="charging-notice">
              {notice}
            </p>
          ) : null}
          {summary === null ? (
            error ? null : (
              <Skeleton />
            )
          ) : months.length === 0 ? (
            <>
              <EmptyState
                title="No home charging sessions yet."
                hint="Import your charger's CSV export to see sessions, monthly totals and estimated costs."
              />
              <Button size="lg" render={<Link to="/energy/charging/import" />}>
                Import a CSV file
              </Button>
            </>
          ) : (
            <>
              <SelectField
                id="charging-month"
                label="Month"
                value={month}
                disabled={loadingMore}
                onChange={(e) => {
                  setMonth(e.target.value);
                  setItems(null);
                  setNotice(null);
                }}
              >
                <option value="">All months</option>
                {months.map((m) => (
                  <option key={m.month} value={m.month}>
                    {monthLabel(m.month)}
                  </option>
                ))}
              </SelectField>
              <h2 className="mt-4 mb-1 text-base">Monthly summary</h2>
              <ul className={LIST} aria-label="Monthly summary, newest first">
                {shown.map((m) => (
                  <MonthSummary key={m.month} month={m} />
                ))}
              </ul>
              <h2 className="mt-4 mb-1 text-base">Sessions</h2>
              {items === null ? (
                <Skeleton />
              ) : (
                <ul className={LIST} aria-label="Sessions, newest first">
                  {items.map((s) => (
                    <SessionItem
                      key={s.id}
                      s={s}
                      onDelete={() => {
                        setDialogError(null);
                        setToDelete(s);
                      }}
                    />
                  ))}
                </ul>
              )}
              <div className={ACTIONS}>
                {nextCursor !== null ? (
                  <Button
                    variant="outline"
                    size="lg"
                    disabled={loadingMore}
                    onClick={() => void loadMore()}
                  >
                    {loadingMore ? 'Loading…' : 'Load older sessions'}
                  </Button>
                ) : null}
                <Button
                  variant="destructive-outline"
                  size="lg"
                  onClick={() => {
                    setDialogError(null);
                    setConfirmAll(true);
                  }}
                >
                  Delete all sessions
                </Button>
              </div>
            </>
          )}
        </>
      )}
      <ConfirmDialog
        open={toDelete !== null}
        title="Delete this session?"
        description={
          toDelete === null
            ? ''
            : `${formatKl(toDelete.started_at)}, ${formatKwh3(toDelete.energy_wh)}. It is removed from home charging only and cannot be undone. Importing the file again would bring it back.`
        }
        confirmLabel="Yes, delete"
        busy={busy}
        cancelDisabled={busy}
        onConfirm={() => void removeOne()}
        onCancel={() => {
          setToDelete(null);
        }}
      >
        {dialogError ? (
          <p role="alert" className={ERROR}>
            {dialogError}
          </p>
        ) : null}
      </ConfirmDialog>
      <ConfirmDialog
        open={confirmAll}
        title="Delete all sessions?"
        description={`This deletes all ${groupDigits(total)} imported ${total === 1 ? 'session' : 'sessions'}. Your rates stay. It cannot be undone, but importing the file again would bring the sessions back.`}
        confirmLabel="Yes, delete all"
        busy={busy}
        cancelDisabled={busy}
        onConfirm={() => void removeAll()}
        onCancel={() => {
          setConfirmAll(false);
        }}
      >
        {dialogError ? (
          <p role="alert" className={ERROR}>
            {dialogError}
          </p>
        ) : null}
      </ConfirmDialog>
    </section>
  );
}
