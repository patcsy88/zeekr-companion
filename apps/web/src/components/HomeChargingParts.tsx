import { Link, useLocation } from 'react-router-dom';
import { cn } from '../lib/cn';
import { MUTED, SMALL } from './ListParts';
import { Button } from './ui/button';
import { Card } from './ui/card';

/** The three pages of home charging (AC-123). They are not tabs: the six main tabs do not change. */
export const HOME_CHARGING_PAGES = [
  { to: '/energy/charging', label: 'Sessions' },
  { to: '/energy/charging/import', label: 'Import' },
  { to: '/energy/charging/rate', label: 'Rate' },
] as const;

/** The title of a home charging page and a small row of links between the three pages. */
export function HomeChargingHeader({ id, title }: { id: string; title: string }) {
  const { pathname } = useLocation();
  return (
    <>
      <h1 id={id}>{title}</h1>
      <nav aria-label="Home charging pages" className="-mx-4 mb-3 overflow-x-auto px-4">
        <ul className="m-0 flex w-max min-w-full list-none gap-1 p-0">
          {HOME_CHARGING_PAGES.map((p) => {
            const active = p.to === pathname;
            return (
              <li key={p.to}>
                <Link
                  to={p.to}
                  aria-current={active ? 'page' : undefined}
                  className={cn(
                    'flex min-h-9 items-center whitespace-nowrap rounded-full px-3.5 font-semibold text-sm no-underline',
                    active ? 'bg-accent text-foreground' : 'text-muted-foreground',
                  )}
                >
                  {p.label}
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
    </>
  );
}

/** What every home charging page shows without a sign-in or a connection (AC-109). */
export function NeedsConnection() {
  return (
    <p className={MUTED} data-testid="charging-offline">
      Needs a connection.
    </p>
  );
}

/** The "Home charging" entry on the Energy page (AC-123). */
export function HomeChargingCard() {
  return (
    <Card
      render={<section />}
      aria-labelledby="home-charging-title"
      className="my-4 gap-2 p-4 [&_p]:my-0"
    >
      <h2 id="home-charging-title" className="m-0 text-base">
        Home charging
      </h2>
      <p className={SMALL}>
        Sessions from your home charger&apos;s CSV export, and what they cost at a rate you set.
        Online only.
      </p>
      <div className="mt-1 flex flex-wrap items-center gap-2">
        {HOME_CHARGING_PAGES.map((p) => (
          <Button key={p.to} variant="outline" size="lg" render={<Link to={p.to} />}>
            {p.label}
          </Button>
        ))}
      </div>
    </Card>
  );
}
