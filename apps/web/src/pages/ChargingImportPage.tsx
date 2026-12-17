import { useEffect, useMemo, useRef, useState, type ChangeEvent } from 'react';
import { Link } from 'react-router-dom';
import { importChargeSessions, listChargeSessions } from '../api/endpoints';
import { describeError } from '../api/errors';
import { ACTIONS, SelectField, TextField } from '../components/Field';
import { HomeChargingHeader, NeedsConnection } from '../components/HomeChargingParts';
import { MUTED, NOTICE, SMALL } from '../components/ListParts';
import { Skeleton } from '../components/Skeleton';
import { Button } from '../components/ui/button';
import { Card } from '../components/ui/card';
import { useConnectivity, useSession } from '../data/hooks';
import { parseChargerCsv, type CsvRejected, type CsvSession } from '../lib/chargerCsv';
import {
  DEFAULT_LABEL,
  STORED_PAGE_LIMIT,
  describeImportFailure,
  loadStoredIndex,
  parseLabel,
  planBatches,
  previewRows,
  runImport,
  serialLabels,
  type ImportTotals,
  type RowStatus,
  type StoredEntry,
  type StoredIndex,
} from '../lib/chargerImport';
import { formatKwh3, groupDigits } from '../lib/homeCharging';
import { formatKl } from '../lib/liveVehicle';

/** How many rows the preview lists for the owner to check against the file. */
const SAMPLE_ROWS = 5;

const STATUS_TEXT: Record<RowStatus, string> = {
  new: 'new',
  same: 'already imported',
  different: 'already imported, different from what is stored',
};

interface Parsed {
  sessions: CsvSession[];
  rejected: CsvRejected[];
  serials: string[];
}

interface Failure {
  message: string;
  details: string[];
  saved: number;
  batchNumber: number;
  batchesTotal: number;
}

const rowsWord = (n: number) => `${groupDigits(n)} ${n === 1 ? 'row' : 'rows'}`;

/**
 * Import from the ChargerSync CSV (AC-110 to AC-115). The file is read in this browser and never
 * uploaded. Choosing it sends nothing from it: the app only reads the saved sessions (the same
 * list as the Sessions page) to tell new rows from ones already imported. Nothing is saved until
 * the owner confirms, and leaving the page or cancelling saves nothing. Online only.
 */
export function ChargingImportPage() {
  const session = useSession();
  const { online } = useConnectivity();
  const active = session.signedIn && online;
  const mounted = useRef(true);
  const [labelText, setLabelText] = useState(DEFAULT_LABEL);
  const [fileKey, setFileKey] = useState(0); // a new key empties the file box
  const [refusal, setRefusal] = useState<string | null>(null);
  const [parsed, setParsed] = useState<Parsed | null>(null);
  const [serialIndex, setSerialIndex] = useState<number | null>(null);
  const [stored, setStored] = useState<StoredIndex | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [importing, setImporting] = useState(false);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [result, setResult] = useState<ImportTotals | null>(null);
  const [failure, setFailure] = useState<Failure | null>(null);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const serial = parsed !== null && serialIndex !== null ? parsed.serials[serialIndex] : undefined;
  const labelParse = parseLabel(labelText);
  const rows = useMemo(
    () =>
      parsed && serial !== undefined ? parsed.sessions.filter((s) => s.serial === serial) : [],
    [parsed, serial],
  );
  const rejected = useMemo(
    () =>
      parsed && serial !== undefined ? parsed.rejected.filter((r) => r.serial === serial) : [],
    [parsed, serial],
  );
  const preview = useMemo(
    () =>
      labelParse.ok && stored && serial !== undefined
        ? previewRows(labelParse.label, rows, stored)
        : null,
    [labelParse, stored, serial, rows],
  );
  const batches = useMemo(
    () => (labelParse.ok ? planBatches(labelParse.label, rows) : []),
    [labelParse, rows],
  );

  async function loadStored(p: Parsed) {
    setLoading(true);
    setLoadError(null);
    try {
      const earliest = p.sessions.reduce(
        (min, s) => Math.min(min, Date.parse(s.startedAt)),
        Infinity,
      );
      const index: StoredIndex =
        p.sessions.length === 0
          ? new Map<string, StoredEntry>()
          : await loadStoredIndex(earliest, (cursor) =>
              listChargeSessions(STORED_PAGE_LIMIT, cursor),
            );
      if (mounted.current) setStored(index);
    } catch (e) {
      if (mounted.current) setLoadError(describeError(e));
    } finally {
      if (mounted.current) setLoading(false);
    }
  }

  function reset() {
    setRefusal(null);
    setParsed(null);
    setSerialIndex(null);
    setStored(null);
    setLoadError(null);
    setFailure(null);
    setFileKey((k) => k + 1);
  }

  async function onFile(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (file === undefined) return;
    reset();
    setResult(null);
    setLoading(true);
    let text: string;
    try {
      text = await file.text();
    } catch {
      if (mounted.current) {
        setRefusal('The file could not be read. Choose it again.');
        setLoading(false);
      }
      return;
    }
    if (!mounted.current) return;
    const outcome = parseChargerCsv(text, Date.now());
    if (!outcome.ok) {
      setRefusal(outcome.message);
      setLoading(false);
      return;
    }
    setParsed(outcome);
    if (outcome.serials.length === 1) setSerialIndex(0);
    await loadStored(outcome);
  }

  async function confirmImport() {
    if (!labelParse.ok || rows.length === 0) return;
    setImporting(true);
    setFailure(null);
    setResult(null);
    setProgress({ done: 0, total: batches.length });
    const outcome = await runImport(
      batches,
      importChargeSessions,
      () => !mounted.current,
      (done, total) => {
        if (mounted.current) setProgress({ done, total });
      },
    );
    if (!mounted.current) return;
    setImporting(false);
    setProgress(null);
    if (outcome.ok) {
      setResult(outcome.totals);
      reset();
      return;
    }
    const { message, details } = describeImportFailure(outcome.error, outcome.failedRows);
    setFailure({
      message,
      details,
      saved: outcome.totals.created,
      batchNumber: outcome.batchesDone + 1,
      batchesTotal: outcome.batchesTotal,
    });
  }

  const labels = parsed ? serialLabels(parsed.serials) : [];
  const countsBySerial = new Map<string, number>();
  for (const r of [...(parsed?.sessions ?? []), ...(parsed?.rejected ?? [])]) {
    countsBySerial.set(r.serial, (countsBySerial.get(r.serial) ?? 0) + 1);
  }
  const otherRows = parsed
    ? parsed.sessions.length + parsed.rejected.length - rows.length - rejected.length
    : 0;
  const busy = loading || importing;
  const canImport = active && !busy && preview !== null && preview.counts.new > 0;

  return (
    <section aria-labelledby="import-title">
      <HomeChargingHeader id="import-title" title="Import charging sessions" />
      {failure ? (
        <div role="alert" className={NOTICE.bad} data-testid="import-failure">
          <p>
            <strong className="font-semibold">
              The import stopped at batch {failure.batchNumber} of {failure.batchesTotal}.
            </strong>{' '}
            {failure.message}
          </p>
          {failure.details.length > 0 ? (
            <ul>
              {failure.details.map((d) => (
                <li key={d}>{d}</li>
              ))}
            </ul>
          ) : null}
          <p>
            {failure.saved === 0
              ? 'No sessions were saved.'
              : `${groupDigits(failure.saved)} new ${failure.saved === 1 ? 'session was' : 'sessions were'} saved before it stopped.`}{' '}
            Nothing is duplicated if you run the same import again: choose Check again, then Import,
            to finish it.
          </p>
        </div>
      ) : null}
      {result ? (
        <div role="status" className={NOTICE.info} data-testid="import-result">
          <h2 className="text-base">Import finished</h2>
          <ul>
            <li>Created: {groupDigits(result.created)}</li>
            <li>Unchanged (already imported): {groupDigits(result.unchanged)}</li>
            <li>Changed (stored values kept): {groupDigits(result.changed.length)}</li>
            <li>Created without an odometer reading: {groupDigits(result.withoutOdometer)}</li>
          </ul>
          {result.changed.length > 0 ? (
            <>
              <p>
                These sessions are already stored with other values. They were not written: the
                stored values are kept.
              </p>
              <ul className="max-h-64 overflow-y-auto" aria-label="Changed sessions">
                {result.changed.map((c) => (
                  <li key={c.started_at}>
                    {formatKl(c.started_at)}: stored end {formatKl(c.stored_ended_at)} and{' '}
                    {formatKwh3(c.stored_energy_wh)}; in the file end{' '}
                    {formatKl(c.received_ended_at)} and {formatKwh3(c.received_energy_wh)}.
                  </li>
                ))}
              </ul>
            </>
          ) : null}
          {result.withoutOdometer > 0 ? (
            <p>
              For some new sessions no stored live reading with an odometer was found during the
              session or within 2 hours of its start. Efficiency needs the odometer of a
              month&apos;s first session and of the next month&apos;s first session.
            </p>
          ) : null}
          <p>
            <Link to="/energy/charging">View the sessions</Link>
          </p>
        </div>
      ) : null}
      {progress ? (
        <p role="status" className={SMALL} data-testid="import-progress">
          Sending batch {Math.min(progress.done + 1, progress.total)} of {progress.total}…
        </p>
      ) : null}
      {!active ? (
        <NeedsConnection />
      ) : (
        <>
          <p className={SMALL}>
            Choose the CSV file exported from ChargerSync. It is read in this browser and is never
            uploaded. Nothing is saved until you confirm, and leaving this page or cancelling saves
            nothing.
          </p>
          <Card render={<form />} className="my-3 flex flex-col gap-4 p-4" aria-label="Import">
            <TextField
              id="import-label"
              label="Charger label"
              hint="1 to 40 characters. It names this charger in the app. The charger's serial number is never sent."
              value={labelText}
              disabled={importing}
              error={labelParse.ok ? null : labelParse.error}
              autoComplete="off"
              onChange={(e) => {
                setLabelText(e.target.value);
              }}
            />
            <TextField
              key={fileKey}
              id="import-file"
              label="ChargerSync CSV file"
              hint="Choosing a file sends nothing from it. The app reads your saved sessions to tell new rows from ones you already imported."
              type="file"
              accept=".csv,text/csv"
              disabled={busy}
              onChange={(e) => void onFile(e)}
            />
            {parsed && parsed.serials.length > 1 ? (
              <SelectField
                id="import-charger"
                label="Charger in this file"
                hint="The file holds more than one charger. Rows of the others are not imported."
                value={serialIndex === null ? '' : String(serialIndex)}
                disabled={busy}
                onChange={(e) => {
                  setSerialIndex(e.target.value === '' ? null : Number(e.target.value));
                  setFailure(null);
                }}
              >
                <option value="">Choose a charger</option>
                {parsed.serials.map((s, i) => (
                  <option key={labels[i]} value={String(i)}>
                    {labels[i]}, {rowsWord(countsBySerial.get(s) ?? 0)}
                  </option>
                ))}
              </SelectField>
            ) : null}
            {serial !== undefined ? (
              <p className={SMALL} data-testid="import-charger">
                {labels[serialIndex ?? 0]} · label {labelParse.ok ? labelParse.label : '…'}
              </p>
            ) : null}
          </Card>
          {refusal ? (
            <p role="alert" className={NOTICE.bad} data-testid="import-refused">
              {refusal}
            </p>
          ) : null}
          {loading && !importing ? <Skeleton /> : null}
          {loadError ? (
            <div role="alert" className={NOTICE.bad}>
              <p>{loadError}</p>
              <Button
                variant="outline"
                onClick={() => {
                  if (parsed) void loadStored(parsed);
                }}
              >
                Try again
              </Button>
            </div>
          ) : null}
          {parsed && parsed.serials.length === 0 && !loading ? (
            <p className={MUTED} data-testid="import-empty">
              The file has the right header but no rows to import.
            </p>
          ) : null}
          {parsed && serial === undefined && parsed.serials.length > 1 ? (
            <p className={MUTED}>Choose which charger to import.</p>
          ) : null}
          {preview ? (
            <Card
              render={<section />}
              aria-labelledby="import-preview-title"
              className="my-3 gap-2 p-4 [&_p]:my-0"
              data-testid="import-preview"
            >
              <h2 id="import-preview-title" className="m-0 text-base">
                Preview
              </h2>
              <ul className="m-0 list-none p-0 text-sm">
                <li data-testid="count-new">New: {groupDigits(preview.counts.new)}</li>
                <li data-testid="count-imported">
                  Already imported: {groupDigits(preview.counts.same + preview.counts.different)}
                </li>
                <li data-testid="count-rejected">Rejected: {groupDigits(rejected.length)}</li>
              </ul>
              {preview.counts.different > 0 ? (
                <p className={SMALL} data-testid="count-different">
                  {groupDigits(preview.counts.different)} of the already imported{' '}
                  {preview.counts.different === 1 ? 'row has' : 'rows have'} another end time or
                  energy than the stored session. They are skipped and the stored values are kept.
                </p>
              ) : null}
              {otherRows > 0 ? (
                <p className={SMALL}>
                  {rowsWord(otherRows)} of other chargers in the file will not be imported.
                </p>
              ) : null}
              {rows.length > 0 ? (
                <>
                  <h3 className="mt-2 mb-0 text-sm">The first rows, to check against your file</h3>
                  <p className={SMALL}>Dates are read day first and times as Kuala Lumpur time.</p>
                  <ul className="m-0 list-none p-0 text-sm" aria-label="First rows">
                    {rows.slice(0, SAMPLE_ROWS).map((r, i) => (
                      <li key={r.row} data-testid="sample-row">
                        Row {r.row}: {formatKl(r.startedAt)} to {formatKl(r.endedAt)},{' '}
                        {formatKwh3(r.energyWh)} ({STATUS_TEXT[preview.statuses[i] ?? 'new']})
                      </li>
                    ))}
                  </ul>
                </>
              ) : null}
              {rejected.length > 0 ? (
                <>
                  <h3 className="mt-2 mb-0 text-sm">Rejected rows</h3>
                  <p className={SMALL}>
                    Row numbers match a spreadsheet: the header is row 1. Rejected rows are not
                    imported.
                  </p>
                  <ul
                    className="m-0 max-h-64 list-none overflow-y-auto p-0 text-sm"
                    aria-label="Rejected rows"
                  >
                    {rejected.map((r) => (
                      <li key={r.row} data-testid="rejected-row">
                        Row {r.row}: {r.reason}
                      </li>
                    ))}
                  </ul>
                </>
              ) : null}
              {preview.counts.new === 0 ? (
                <p className={SMALL}>
                  {rows.length === 0
                    ? 'There is nothing to import from this charger.'
                    : 'Nothing new to import: every row is already imported.'}
                </p>
              ) : (
                <p className={SMALL}>
                  {groupDigits(rows.length)} {rows.length === 1 ? 'row' : 'rows'} will be sent in{' '}
                  {batches.length} {batches.length === 1 ? 'batch' : 'batches'}. Rows already
                  imported are left as they are.
                </p>
              )}
              <div className={ACTIONS}>
                <Button size="lg" disabled={!canImport} onClick={() => void confirmImport()}>
                  {`Import ${groupDigits(preview.counts.new)} new ${preview.counts.new === 1 ? 'session' : 'sessions'}`}
                </Button>
                <Button variant="outline" size="lg" disabled={importing} onClick={reset}>
                  Cancel
                </Button>
              </div>
            </Card>
          ) : null}
          {failure && parsed ? (
            <div className={ACTIONS}>
              <Button
                variant="outline"
                size="lg"
                disabled={busy}
                onClick={() => {
                  void loadStored(parsed);
                }}
              >
                Check again
              </Button>
            </div>
          ) : null}
          {!parsed && !refusal && !loading && !result ? (
            <p className={SMALL}>
              The first row of the file must be exactly: Charger SN, Start Time, End Time, Energy,
              Duration, Cost.
            </p>
          ) : null}
        </>
      )}
    </section>
  );
}
