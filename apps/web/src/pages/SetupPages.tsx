import { Link } from 'react-router-dom';
import { PushCard } from '../components/PushCard';
import { RulesCard } from '../components/RulesCard';
import { EmptyState, HEAD, LIST, MUTED, SMALL } from '../components/ListParts';
import { ReminderItem } from '../components/ReminderParts';
import { Skeleton } from '../components/Skeleton';
import { Button } from '../components/ui/button';
import { Card } from '../components/ui/card';
import { useReminders } from '../data/hooks';
import { VehicleProfile } from './VehiclePage';

export function SetupPage() {
  return (
    <section aria-labelledby="setup-title">
      <h1 id="setup-title">Setup</h1>
      <VehicleProfile />
    </section>
  );
}

/** Road tax and insurance reminders with their renewal details. Service reminders stay in Maintenance. */
export function RenewalsPage() {
  const snap = useReminders();
  if (snap === undefined) return <Skeleton />;
  const renewals = snap.views.filter((v) => v.reminder.kind !== 'service');
  const open = renewals.filter((v) => v.reminder.status !== 'completed');
  const done = renewals.filter((v) => v.reminder.status === 'completed');
  return (
    <section aria-labelledby="renewals-title">
      <div className={HEAD}>
        <h1 id="renewals-title">Renewals</h1>
        <Button size="lg" render={<Link to="/reminders/new" />}>
          Add renewal
        </Button>
      </div>
      <p className={SMALL}>
        Road tax and insurance. Service reminders are under Maintenance, Reminders.
      </p>
      {renewals.length === 0 ? (
        <EmptyState
          title="No renewals yet."
          hint="Add a reminder and choose Insurance renewal or Road tax renewal."
        />
      ) : (
        <>
          <h2>Open</h2>
          {open.length === 0 ? (
            <p className={MUTED}>Nothing open.</p>
          ) : (
            <ul className={LIST} aria-label="Open renewals">
              {open.map((v) => (
                <ReminderItem key={v.reminder.id} view={v} basis={snap.basis} today={snap.today} />
              ))}
            </ul>
          )}
          {done.length > 0 ? (
            <>
              <h2>Done</h2>
              <ul className={LIST} aria-label="Completed renewals">
                {done.map((v) => (
                  <ReminderItem
                    key={v.reminder.id}
                    view={v}
                    basis={snap.basis}
                    today={snap.today}
                  />
                ))}
              </ul>
            </>
          ) : null}
        </>
      )}
    </section>
  );
}

export function NotificationsPage() {
  return (
    <section aria-labelledby="notif-title">
      <h1 id="notif-title">Notifications</h1>
      <PushCard />
      <RulesCard />
    </section>
  );
}

/** Set at build time from the release tag (infra/web.Dockerfile); a local build has none. */
const APP_VERSION = (import.meta.env.VITE_APP_VERSION as string | undefined) || 'development build';

const BUILT_WITH: [string, string][] = [
  ['App', 'React, Vite, TypeScript, Tailwind CSS, Base UI'],
  ['Offline', 'Installable web app (PWA), IndexedDB, Workbox'],
  ['Server', 'Python, FastAPI, SQLAlchemy'],
  ['Database', 'PostgreSQL'],
  ['Hosting', 'Docker Compose, Caddy'],
  ['Optional', 'Sentry, LangChain with Anthropic (both off unless configured)'],
];

export function AboutPage() {
  return (
    <section aria-labelledby="about-title">
      <h1 id="about-title">About</h1>
      <Card className="my-3 gap-1 p-5" data-testid="about-card">
        <p className="m-0 font-bold text-2xl tracking-tight">Zeekr Companion</p>
        <dl className="m-0 mt-2 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
          <dt className={MUTED}>Version</dt>
          <dd className="m-0" data-testid="app-version">
            {APP_VERSION}
          </dd>
          <dt className={MUTED}>Licence</dt>
          <dd className="m-0">Apache License 2.0</dd>
        </dl>
        <p className="m-0 mt-2">🄯 2026 Unlimited Limited</p>
        <p className={`${SMALL} m-0 mt-2`}>
          An independent personal project. Not affiliated with or endorsed by Zeekr.
        </p>
      </Card>
      <h2>Built with</h2>
      <Card className="my-3 p-5">
        <dl className="m-0 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1" aria-label="Technologies">
          {BUILT_WITH.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className={MUTED}>{k}</dt>
              <dd className="m-0">{v}</dd>
            </div>
          ))}
        </dl>
      </Card>
      <p className={SMALL}>Full list with licences: docs/third-party in the repository.</p>
    </section>
  );
}
