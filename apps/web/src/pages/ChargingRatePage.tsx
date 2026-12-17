import { useEffect, useRef, useState, type FormEvent } from 'react';
import { createChargingRate, deleteChargingRate, listChargingRates } from '../api/endpoints';
import { ApiError } from '../api/client';
import { describeError } from '../api/errors';
import type { ChargingRate } from '../api/types';
import { ConfirmDialog } from '../components/ConfirmDialog';
import { ACTIONS, ERROR, FORM, TextField } from '../components/Field';
import { HomeChargingHeader, NeedsConnection } from '../components/HomeChargingParts';
import { EmptyState, LIST, NOTICE, SMALL, TITLE, META } from '../components/ListParts';
import { Skeleton } from '../components/Skeleton';
import { Button } from '../components/ui/button';
import { Card } from '../components/ui/card';
import { useConnectivity, useSession } from '../data/hooks';
import { formatDate, isIsoDate, klToday } from '../lib/dates';
import { formatRate, parseSenPerKwh } from '../lib/homeCharging';
import { cn } from '../lib/cn';
import { uuid } from '../lib/uuid';

const MIN_DATE = '2000-01-01';

/** The flat rate the owner pays per kWh, with the date it starts. Nothing is suggested or looked up. Online only. */
export function ChargingRatePage() {
  const session = useSession();
  const { online } = useConnectivity();
  const active = session.signedIn && online;
  const [rates, setRates] = useState<ChargingRate[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reloads, setReloads] = useState(0);
  const [rateText, setRateText] = useState('');
  const [from, setFrom] = useState(() => klToday());
  const [rateError, setRateError] = useState<string | null>(null);
  const [dateError, setDateError] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [toDelete, setToDelete] = useState<ChargingRate | null>(null);
  const [busy, setBusy] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);
  // One id per set of values: a retry after a lost answer is an exact replay (200), while changed
  // values get a new id instead of a 409 for "same id, different content".
  const attempt = useRef<{ key: string; id: string } | null>(null);

  useEffect(() => {
    if (!active) return;
    let live = true;
    void (async () => {
      try {
        const list = await listChargingRates();
        if (!live) return;
        setRates(list.items);
        setError(null);
      } catch (e) {
        if (live) setError(describeError(e));
      }
    })();
    return () => {
      live = false;
    };
  }, [active, reloads]);

  async function save(e: FormEvent) {
    e.preventDefault();
    setNotice(null);
    setFormError(null);
    const parsed = parseSenPerKwh(rateText);
    setRateError(parsed.ok ? null : parsed.error);
    const dateOk = isIsoDate(from) && from >= MIN_DATE;
    setDateError(dateOk ? null : 'Enter the date the rate starts, from 1 January 2000.');
    if (!parsed.ok || !dateOk) return;

    const key = `${from}|${String(parsed.centisen)}`;
    const current = attempt.current?.key === key ? attempt.current : { key, id: uuid() };
    attempt.current = current;
    setSaving(true);
    try {
      await createChargingRate({
        id: current.id,
        effective_from: from,
        rate_centisen_per_kwh: parsed.centisen,
      });
      attempt.current = null;
      setRateText('');
      setNotice('Rate saved.');
      setReloads((n) => n + 1);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setFormError(
          'A rate already starts on that date. Delete it first, or choose another date.',
        );
      } else if (err instanceof ApiError && err.status === 400 && err.details.length > 0) {
        setFormError(err.details.map((d) => `${d.field}: ${d.issue}`).join('; '));
      } else {
        setFormError(describeError(err));
      }
    } finally {
      setSaving(false);
    }
  }

  async function remove() {
    if (toDelete === null) return;
    setBusy(true);
    setDialogError(null);
    try {
      try {
        await deleteChargingRate(toDelete.id);
      } catch (e) {
        // Already gone (deleted on another device): the result is the one the owner asked for.
        if (!(e instanceof ApiError && e.status === 404)) throw e;
      }
      setToDelete(null);
      setNotice('Rate deleted.');
      setReloads((n) => n + 1);
    } catch (e) {
      setDialogError(describeError(e));
    } finally {
      setBusy(false);
    }
  }

  const today = klToday();
  const newestFirst = [...(rates ?? [])].sort((a, b) =>
    a.effective_from < b.effective_from ? 1 : -1,
  );
  const inForce = newestFirst.find((r) => r.effective_from <= today)?.id;

  return (
    <section aria-labelledby="rate-title">
      <HomeChargingHeader id="rate-title" title="Charging rate" />
      {!active ? (
        <NeedsConnection />
      ) : (
        <>
          <p className={SMALL}>
            The flat rate you pay per kWh at home, in sen. Costs on the sessions pages are estimated
            at this rate and are never a bill. The app does not suggest or look up a rate, and there
            is no time-of-use rate. A session uses the rate with the latest start date on or before
            its own date.
          </p>
          <Card
            render={<form />}
            className={cn(FORM, 'my-3 gap-4 p-4')}
            aria-label="Add a rate"
            onSubmit={(e) => void save(e)}
          >
            <TextField
              id="rate-sen"
              label="Rate (sen per kWh)"
              hint="From 0.01 to 1000.00 sen, with up to 2 decimals. For example 30 or 31.5."
              inputMode="decimal"
              autoComplete="off"
              value={rateText}
              error={rateError}
              onChange={(e) => {
                setRateText(e.target.value);
              }}
            />
            <TextField
              id="rate-from"
              label="Effective from"
              hint="A date in the future is allowed, so a change you know is coming can be entered."
              type="date"
              value={from}
              error={dateError}
              onChange={(e) => {
                setFrom(e.target.value);
              }}
            />
            {formError ? (
              <p role="alert" className={ERROR}>
                {formError}
              </p>
            ) : null}
            <div className={ACTIONS}>
              <Button type="submit" size="lg" disabled={saving}>
                {saving ? 'Saving…' : 'Save rate'}
              </Button>
            </div>
          </Card>
          {error ? (
            <p role="alert" className={ERROR}>
              {error}
            </p>
          ) : null}
          {notice ? (
            <p role="status" className={NOTICE.info} data-testid="rate-notice">
              {notice}
            </p>
          ) : null}
          <h2 className="mt-4 mb-1 text-base">Rate history</h2>
          {rates === null ? (
            error ? null : (
              <Skeleton />
            )
          ) : rates.length === 0 ? (
            <EmptyState
              title="No rate set."
              hint="Add a rate to see estimated costs. Until then costs show “set a rate”."
            />
          ) : (
            <ul className={LIST} aria-label="Rate history, newest first">
              {newestFirst.map((r) => (
                <Card
                  render={<li />}
                  key={r.id}
                  data-testid="charging-rate"
                  className="gap-1 p-3 [&_p]:my-0"
                >
                  <span className={TITLE}>{formatRate(r.rate_centisen_per_kwh)}</span>
                  <span className={META}>
                    From <time dateTime={r.effective_from}>{formatDate(r.effective_from)}</time>
                    {r.id === inForce ? ' · in force today' : ''}
                    {r.effective_from > today ? ' · starts later' : ''}
                  </span>
                  <div className="mt-1">
                    <Button
                      variant="destructive-outline"
                      size="sm"
                      aria-label={`Delete the rate from ${formatDate(r.effective_from)}`}
                      onClick={() => {
                        setDialogError(null);
                        setToDelete(r);
                      }}
                    >
                      Delete
                    </Button>
                  </div>
                </Card>
              ))}
            </ul>
          )}
        </>
      )}
      <ConfirmDialog
        open={toDelete !== null}
        title="Delete this rate?"
        description={
          toDelete === null
            ? ''
            : `${formatRate(toDelete.rate_centisen_per_kwh)} from ${formatDate(toDelete.effective_from)}. Sessions that used it are costed at the rate before it, or show “set a rate” when there is none. It cannot be undone.`
        }
        confirmLabel="Yes, delete"
        busy={busy}
        cancelDisabled={busy}
        onConfirm={() => void remove()}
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
    </section>
  );
}
