import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from '../src/App';
import { assertContractPath, request } from '../src/api/client';
import {
  deleteAllChargeSessions,
  deleteChargeSession,
  deleteChargingRate,
  getChargeSessionSummary,
  importChargeSessions,
  listChargeSessions,
  listChargingRates,
  createChargingRate,
} from '../src/api/endpoints';
import type { ChargeSessionMonth } from '../src/api/types';
import { MonthSummary } from '../src/components/MonthSummary';
import { setToken } from '../src/auth/session';
import { reportReachable } from '../src/lib/connectivity';
import {
  charging,
  homeCharging,
  resetCharging,
  serveCharging,
  session,
  stopTracing,
  storageDump,
  traceRequests,
} from './charging-helpers';
import { err, server } from './server';

const ID = 'c0000000-0000-4000-8000-000000000001';

const EFFICIENCY_NONE: ChargeSessionMonth['efficiency'] = {
  status: 'not_enough_odometer_data',
  wh_per_100_km: null,
  distance_km: null,
  energy_wh: null,
  coverage: null,
};

function month(over: Partial<ChargeSessionMonth> = {}): ChargeSessionMonth {
  return {
    month: '2026-11',
    sessions: 20,
    energy_wh: 420_000,
    estimated_cost_minor: 12_600,
    uncosted_sessions: 0,
    efficiency: {
      status: 'ok',
      wh_per_100_km: 21_000,
      distance_km: 2000,
      energy_wh: 420_000,
      coverage: { charging_expenses: 0, charging_expenses_energy_wh: 0 },
    },
    ...over,
  };
}

function open(path = '/energy/charging') {
  window.history.pushState(null, '', path);
  setToken('tok-test', 3600);
  return userEvent.setup();
}

beforeEach(() => {
  resetCharging();
  serveCharging();
});
afterEach(stopTracing);

describe('AC-109: request paths and headers', () => {
  it('allows only the eight home charger endpoints', () => {
    for (const ok of [
      '/charge-sessions',
      '/charge-sessions?limit=50',
      '/charge-sessions?limit=50&cursor=abc-_.~%3D&month=2026-12',
      '/charge-sessions?confirm=delete_all',
      '/charge-sessions/import',
      '/charge-sessions/summary',
      `/charge-sessions/${ID}`,
      '/charging-rates',
      `/charging-rates/${ID}`,
    ])
      expect(() => {
        assertContractPath(ok);
      }).not.toThrow();
    for (const bad of [
      '/charge-sessions/',
      '/charge-sessions/other',
      '/charge-sessions/import?x=1',
      '/charge-sessions/summary?from_month=2026-01',
      `/charge-sessions/${ID}?x=1`,
      `/charge-sessions/${ID}/x`,
      '/charge-sessions/..%2Fvehicle',
      '/charge-sessions/not-a-uuid',
      '/charge-sessions?a=b?c',
      '/charge-sessions?x=<script>',
      '/charging-rates?x=1',
      '/charging-rates/other',
      `/charging-rates/${ID}/x`,
      '/charging-rates/..%2Fvehicle',
    ])
      expect(() => {
        assertContractPath(bad);
      }).toThrow();
  });

  it('sends every call with the token, no-store and the contract method and path', async () => {
    setToken('tok-test', 3600);
    const calls: Array<{ url: string; method: string; cache: string; auth: string }> = [];
    const real = globalThis.fetch;
    vi.spyOn(globalThis, 'fetch').mockImplementation((input, init) => {
      const headers = new Headers(init?.headers);
      calls.push({
        url: typeof input === 'string' ? input : input instanceof URL ? input.href : input.url,
        method: init?.method ?? 'GET',
        cache: String(init?.cache),
        auth: headers.get('Authorization') ?? '',
      });
      return real(input, init);
    });
    const body = { charger_label: 'Home', sessions: [] };
    await Promise.allSettled([
      importChargeSessions(body),
      listChargeSessions(100, 'abc', '2026-12'),
      getChargeSessionSummary(),
      deleteChargeSession(ID),
      deleteAllChargeSessions(),
      listChargingRates(),
      createChargingRate({ id: ID, effective_from: '2026-01-01', rate_centisen_per_kwh: 3000 }),
      deleteChargingRate(ID),
    ]);
    const api = calls.filter((c) => c.url.includes('/api/v1/'));
    const asText = (c: { method: string; url: string }) => {
      const u = new URL(c.url, 'http://localhost');
      return `${c.method} ${u.pathname}${u.search}`;
    };
    expect(api.map(asText).sort()).toEqual(
      [
        'POST /api/v1/charge-sessions/import',
        'GET /api/v1/charge-sessions?limit=100&cursor=abc&month=2026-12',
        'GET /api/v1/charge-sessions/summary',
        `DELETE /api/v1/charge-sessions/${ID}`,
        'DELETE /api/v1/charge-sessions?confirm=delete_all',
        'GET /api/v1/charging-rates',
        'POST /api/v1/charging-rates',
        `DELETE /api/v1/charging-rates/${ID}`,
      ].sort(),
    );
    expect(api.every((c) => c.cache === 'no-store' && c.auth === 'Bearer tok-test')).toBe(true);
  });

  it('refuses a bad path without calling fetch', async () => {
    setToken('tok-test', 3600);
    const spy = vi.spyOn(globalThis, 'fetch');
    await expect(request({ method: 'GET', path: '/charge-sessions/x' })).rejects.toMatchObject({
      name: 'ClientError',
    });
    await expect(deleteChargeSession('../vehicle')).rejects.toBeTruthy();
    expect(spy).not.toHaveBeenCalled();
  });

  it('makes no request without a token', async () => {
    const spy = vi.spyOn(globalThis, 'fetch');
    await expect(listChargingRates()).rejects.toMatchObject({ status: 401 });
    expect(spy).not.toHaveBeenCalled();
  });
});

describe('AC-123: the Energy tab entry and the routes', () => {
  function serveEnergy() {
    // A real API error keeps the page online; an unhandled request would mark the server unreachable.
    server.use(
      http.get('*/api/v1/live-vehicle', () => err(500, 'internal_error', 'Not needed here.')),
    );
  }

  it('Energy shows a Home charging entry that leads to the sessions, the import and the rate', async () => {
    serveEnergy();
    open('/energy');
    render(<App />);
    const entry = await screen.findByRole('region', { name: 'Home charging' });
    expect(within(entry).getByRole('link', { name: 'Sessions' })).toHaveAttribute(
      'href',
      '/energy/charging',
    );
    expect(within(entry).getByRole('link', { name: 'Import' })).toHaveAttribute(
      'href',
      '/energy/charging/import',
    );
    expect(within(entry).getByRole('link', { name: 'Rate' })).toHaveAttribute(
      'href',
      '/energy/charging/rate',
    );
  });

  it('leaves the six tabs as they are and keeps Energy highlighted on every home charging page', async () => {
    serveEnergy();
    for (const path of ['/energy/charging', '/energy/charging/import', '/energy/charging/rate']) {
      open(path);
      const { unmount } = render(<App />);
      const main = await screen.findByRole('navigation', { name: 'Main' });
      expect(
        within(main)
          .getAllByRole('link')
          .map((l) => l.textContent),
      ).toEqual(['Vehicle', 'Driving', 'Security', 'Energy', 'Maintenance', 'Setup']);
      expect(
        within(main)
          .getAllByRole('link')
          .filter((l) => l.getAttribute('aria-current') === 'page')
          .map((l) => l.textContent),
      ).toEqual(['Energy']);
      // No sub-tab row for Energy; the page has its own small row of three links.
      expect(screen.queryByRole('navigation', { name: 'Energy pages' })).toBeNull();
      const pages = screen.getByRole('navigation', { name: 'Home charging pages' });
      expect(
        within(pages)
          .getAllByRole('link')
          .map((l) => l.textContent),
      ).toEqual(['Sessions', 'Import', 'Rate']);
      expect(
        within(pages)
          .getAllByRole('link')
          .filter((l) => l.getAttribute('aria-current') === 'page'),
      ).toHaveLength(1);
      unmount();
    }
  });

  it('walks from the Energy entry to each page by its link', async () => {
    serveEnergy();
    const user = open('/energy');
    render(<App />);
    const entry = await screen.findByRole('region', { name: 'Home charging' });
    await user.click(within(entry).getByRole('link', { name: 'Rate' }));
    expect(await screen.findByRole('heading', { name: 'Charging rate' })).toBeInTheDocument();
    const pages = screen.getByRole('navigation', { name: 'Home charging pages' });
    await user.click(within(pages).getByRole('link', { name: 'Import' }));
    expect(
      await screen.findByRole('heading', { name: 'Import charging sessions' }),
    ).toBeInTheDocument();
    // Each page draws its own row of links, so look the row up again.
    await user.click(
      within(screen.getByRole('navigation', { name: 'Home charging pages' })).getByRole('link', {
        name: 'Sessions',
      }),
    );
    expect(
      await screen.findByRole('heading', { name: 'Home charging', level: 1 }),
    ).toBeInTheDocument();
  });
});

describe('AC-118: the sessions list', () => {
  it('lists the sessions newest first, in Kuala Lumpur time, with kWh to 3 decimals', async () => {
    charging.sessions = [
      session({
        started_at: '2026-12-01T02:00:00Z',
        ended_at: '2026-12-01T03:00:00Z',
        energy_wh: 1,
      }),
      session({ started_at: '2026-12-11T06:30:00Z' }),
      session({
        started_at: '2026-12-05T10:00:00Z',
        ended_at: '2026-12-05T11:00:00Z',
        energy_wh: 12_345,
      }),
    ];
    charging.summary = { currency: 'MYR', months: [month({ month: '2026-12' })] };
    open();
    render(<App />);
    const items = await screen.findAllByTestId('charge-session');
    expect(items.map((i) => within(i).getByRole('heading').textContent)).toEqual([
      '11 Dec 2026, 14:30 (KL)',
      '5 Dec 2026, 18:00 (KL)',
      '1 Dec 2026, 10:00 (KL)',
    ]);
    expect(items[0]).toHaveTextContent('87.424 kWh');
    expect(items[0]).toHaveTextContent('Ended 12 Dec 2026, 07:18 (KL)');
    expect(items[1]).toHaveTextContent('12.345 kWh');
    expect(items[2]).toHaveTextContent('0.001 kWh');
  });

  it('shows the cost labelled as an estimate, "set a rate" without one, and the odometer', async () => {
    charging.sessions = [
      session({
        started_at: '2026-12-11T06:30:00Z',
        estimated_cost_minor: 370,
        rate_centisen_per_kwh: 3000,
      }),
      session({
        started_at: '2026-12-10T06:30:00Z',
        estimated_cost_minor: null,
        rate_centisen_per_kwh: null,
        odometer_km_at_start: null,
      }),
    ];
    charging.summary = { currency: 'MYR', months: [month({ month: '2026-12' })] };
    open();
    render(<App />);
    const [costed, uncosted] = await screen.findAllByTestId('charge-session');
    expect(costed).toHaveTextContent('Cost: RM 3.70 estimated at your rate (30.00 sen per kWh)');
    expect(costed).toHaveTextContent('Odometer at the start: 15,230 km');
    expect(uncosted).toHaveTextContent('Cost: set a rate');
    expect(uncosted).not.toHaveTextContent('RM');
    expect(uncosted).toHaveTextContent('Odometer at the start: no reading found');
  });

  it('pages with the cursor and stops offering more at the end', async () => {
    charging.pageCap = 2;
    charging.sessions = [1, 2, 3, 4, 5].map((d) =>
      session({ started_at: `2026-12-0${String(d)}T02:00:00Z` }),
    );
    charging.summary = { currency: 'MYR', months: [month({ month: '2026-12', sessions: 5 })] };
    const user = open();
    render(<App />);
    await waitFor(() => {
      expect(screen.getAllByTestId('charge-session')).toHaveLength(2);
    });
    await user.click(screen.getByRole('button', { name: 'Load older sessions' }));
    await waitFor(() => {
      expect(screen.getAllByTestId('charge-session')).toHaveLength(4);
    });
    await user.click(screen.getByRole('button', { name: 'Load older sessions' }));
    await waitFor(() => {
      expect(screen.getAllByTestId('charge-session')).toHaveLength(5);
    });
    expect(screen.queryByRole('button', { name: 'Load older sessions' })).toBeNull();
    expect(charging.lists.map((q) => new URLSearchParams(q).get('cursor'))).toEqual([
      null,
      '2',
      '4',
    ]);
  });

  it('filters by month: the list asks for that month and only its summary shows', async () => {
    charging.sessions = [
      session({ started_at: '2026-12-11T06:30:00Z' }),
      session({ started_at: '2026-11-20T06:30:00Z', energy_wh: 5000 }),
    ];
    charging.summary = {
      currency: 'MYR',
      months: [month({ month: '2026-12', sessions: 1 }), month({ month: '2026-11', sessions: 1 })],
    };
    const user = open();
    render(<App />);
    await screen.findAllByTestId('month-summary');
    expect(screen.getAllByTestId('month-summary')).toHaveLength(2);
    expect(screen.getAllByTestId('charge-session')).toHaveLength(2);
    await user.selectOptions(screen.getByLabelText('Month'), '2026-11');
    await waitFor(() => {
      expect(screen.getAllByTestId('charge-session')).toHaveLength(1);
    });
    expect(screen.getByTestId('charge-session')).toHaveTextContent('5.000 kWh');
    expect(screen.getAllByTestId('month-summary')).toHaveLength(1);
    expect(screen.getByTestId('month-summary')).toHaveTextContent('November 2026');
    expect(charging.lists.some((q) => new URLSearchParams(q).get('month') === '2026-11')).toBe(
      true,
    );
    // The unfiltered view comes back.
    await user.selectOptions(screen.getByLabelText('Month'), '');
    await waitFor(() => {
      expect(screen.getAllByTestId('charge-session')).toHaveLength(2);
    });
  });

  it('shows an empty state with a way to import', async () => {
    open();
    render(<App />);
    expect(await screen.findByText('No home charging sessions yet.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Import a CSV file' })).toHaveAttribute(
      'href',
      '/energy/charging/import',
    );
    expect(screen.queryByTestId('month-summary')).toBeNull();
  });

  it('shows the API error in words and keeps the page', async () => {
    server.use(
      http.get('*/api/v1/charge-sessions/summary', () =>
        err(500, 'internal_error', 'Internal server error.'),
      ),
    );
    open();
    render(<App />);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'The server had a problem. Try again in a moment.',
    );
    expect(screen.getByRole('heading', { name: 'Home charging', level: 1 })).toBeInTheDocument();
  });

  it('asks for the password again on a 401, as the other pages do', async () => {
    server.use(
      http.get('*/api/v1/charge-sessions/summary', () => err(401, 'unauthenticated', 'Expired.')),
    );
    open();
    render(<App />);
    expect(await screen.findByText(/Your session ended/)).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Home charging', level: 1 })).toBeNull();
  });
});

describe('AC-109: online only', () => {
  it('without a connection every page says it needs one, and loads nothing', async () => {
    // A phone with no connection: the browser says offline and every request fails.
    vi.spyOn(window.navigator, 'onLine', 'get').mockReturnValue(false);
    server.use(http.all('*', () => HttpResponse.error()));
    reportReachable(false); // as when the app starts with navigator.onLine already false
    const trace = traceRequests();
    for (const path of ['/energy/charging', '/energy/charging/import', '/energy/charging/rate']) {
      open(path);
      const { unmount } = render(<App />);
      expect(await screen.findByText('Needs a connection.')).toBeInTheDocument();
      expect(screen.queryByLabelText('ChargerSync CSV file')).toBeNull();
      expect(screen.queryByRole('button', { name: /Save rate|Delete all/ })).toBeNull();
      unmount();
    }
    expect(homeCharging(trace)).toEqual([]);
  });

  it('switches to the explanation when the connection drops, and nothing is queued or cached', async () => {
    charging.sessions = [session()];
    charging.summary = { currency: 'MYR', months: [month({ month: '2026-12', sessions: 1 })] };
    open();
    render(<App />);
    await screen.findByTestId('charge-session');
    reportReachable(false);
    expect(await screen.findByText('Needs a connection.')).toBeInTheDocument();
    expect(screen.queryByTestId('charge-session')).toBeNull();
    const dump = await storageDump();
    expect(dump).not.toContain('87424');
    expect(dump).not.toContain('2026-12-11T06:30:00Z');
    expect(dump).not.toMatch(/charge-session|charging-rate|energy_wh|started_at/);
  });
});

describe('AC-118: delete one session, and all', () => {
  const seed = () => {
    charging.sessions = [
      session({ started_at: '2026-12-11T06:30:00Z' }),
      session({ started_at: '2026-12-10T06:30:00Z', energy_wh: 5000 }),
    ];
    charging.summary = { currency: 'MYR', months: [month({ month: '2026-12', sessions: 2 })] };
  };

  it('asks first; Cancel deletes nothing', async () => {
    seed();
    const user = open();
    render(<App />);
    await user.click(await screen.findByRole('button', { name: 'Delete 11 Dec 2026, 14:30 (KL)' }));
    const dialog = await screen.findByRole('alertdialog', { name: 'Delete this session?' });
    expect(dialog).toHaveTextContent('87.424 kWh');
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
    });
    expect(charging.deletes).toEqual([]);
    expect(screen.getAllByTestId('charge-session')).toHaveLength(2);
  });

  it('deletes only the chosen session after the confirmation and reloads the list', async () => {
    seed();
    const [first] = charging.sessions;
    const user = open();
    render(<App />);
    await user.click(await screen.findByRole('button', { name: 'Delete 11 Dec 2026, 14:30 (KL)' }));
    await user.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Yes, delete' }),
    );
    await waitFor(() => {
      expect(screen.getAllByTestId('charge-session')).toHaveLength(1);
    });
    expect(charging.deletes).toEqual([first?.id]);
    expect(screen.getByTestId('charging-notice')).toHaveTextContent('Session deleted.');
    expect(screen.getByTestId('charge-session')).toHaveTextContent('5.000 kWh');
  });

  it('treats "already deleted" (404) as done', async () => {
    seed();
    server.use(http.delete('*/api/v1/charge-sessions/:id', () => err(404, 'not_found', 'Gone.')));
    const user = open();
    render(<App />);
    await user.click(await screen.findByRole('button', { name: 'Delete 11 Dec 2026, 14:30 (KL)' }));
    await user.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Yes, delete' }),
    );
    expect(await screen.findByTestId('charging-notice')).toHaveTextContent('Session deleted.');
    expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
  });

  it('keeps the dialog and says why when the delete fails', async () => {
    seed();
    server.use(
      http.delete('*/api/v1/charge-sessions/:id', () =>
        err(500, 'internal_error', 'Internal server error.'),
      ),
    );
    const user = open();
    render(<App />);
    await user.click(await screen.findByRole('button', { name: 'Delete 11 Dec 2026, 14:30 (KL)' }));
    const dialog = await screen.findByRole('alertdialog');
    await user.click(within(dialog).getByRole('button', { name: 'Yes, delete' }));
    expect(await within(dialog).findByRole('alert')).toHaveTextContent('The server had a problem');
    expect(screen.getAllByTestId('charge-session')).toHaveLength(2);
  });

  it('delete all asks first, then sends confirm=delete_all and shows how many went', async () => {
    seed();
    const user = open();
    render(<App />);
    await user.click(await screen.findByRole('button', { name: 'Delete all sessions' }));
    const dialog = await screen.findByRole('alertdialog', { name: 'Delete all sessions?' });
    expect(dialog).toHaveTextContent('all 2 imported sessions');
    expect(dialog).toHaveTextContent('Your rates stay');
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
    });
    expect(charging.deleteAlls).toEqual([]);

    await user.click(screen.getByRole('button', { name: 'Delete all sessions' }));
    await user.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', {
        name: 'Yes, delete all',
      }),
    );
    expect(await screen.findByTestId('charging-notice')).toHaveTextContent('Deleted 2 sessions.');
    expect(charging.deleteAlls).toEqual(['?confirm=delete_all']);
    expect(await screen.findByText('No home charging sessions yet.')).toBeInTheDocument();
  });
});

describe('AC-118 to AC-120: the monthly summary', () => {
  function renderMonth(m: ChargeSessionMonth) {
    render(
      <MemoryRouter>
        <ul>
          <MonthSummary month={m} />
        </ul>
      </MemoryRouter>,
    );
    return screen.getByTestId('month-summary');
  }

  it('shows the count, the kWh to 3 decimals and the cost labelled as an estimate', () => {
    const card = renderMonth(
      month({ sessions: 1234, energy_wh: 1_234_567, estimated_cost_minor: 370 }),
    );
    expect(card).toHaveTextContent('November 2026');
    expect(card).toHaveTextContent('Sessions1,234');
    expect(card).toHaveTextContent('1,234.567 kWh');
    expect(screen.getByTestId('month-cost')).toHaveTextContent('RM 3.70 estimated at your rate');
    expect(card).not.toHaveTextContent('set a rate');
  });

  it.each([
    [370, 'RM 3.70'],
    [1, 'RM 0.01'],
    [0, 'RM 0.00'],
    [1_000_000, 'RM 10,000.00'],
  ])('shows %d sen as %s', (sen, text) => {
    renderMonth(month({ estimated_cost_minor: sen }));
    expect(screen.getByTestId('month-cost')).toHaveTextContent(`${text} estimated at your rate`);
  });

  it('says "set a rate" and links to the rate when no session has a rate', () => {
    renderMonth(month({ estimated_cost_minor: null, uncosted_sessions: 20 }));
    const cost = screen.getByTestId('month-cost');
    expect(cost).toHaveTextContent('set a rate');
    expect(cost).not.toHaveTextContent('estimated at your rate');
    expect(within(cost).getByRole('link', { name: 'set a rate' })).toHaveAttribute(
      'href',
      '/energy/charging/rate',
    );
    expect(screen.queryByTestId('uncosted-note')).toBeNull();
  });

  it('notes the sessions that had no rate in force', () => {
    renderMonth(month({ estimated_cost_minor: 500, uncosted_sessions: 3 }));
    expect(screen.getByTestId('uncosted-note')).toHaveTextContent('3');
    expect(screen.getByTestId('uncosted-note')).toHaveTextContent('not in this estimate');
  });

  it.each([
    [21_000, 420_000, 2000, '21.0'],
    [20_238, 123_450, 610, '20.2'],
    [20_501, 82_002, 400, '20.5'],
    [21_000, 63_000, 300, '21.0'],
  ])('shows %d Wh per 100 km as %s kWh per 100 km at the wall', (wh, energy, km, text) => {
    renderMonth(
      month({
        efficiency: {
          status: 'ok',
          wh_per_100_km: wh,
          distance_km: km,
          energy_wh: energy,
          coverage: { charging_expenses: 0, charging_expenses_energy_wh: 0 },
        },
      }),
    );
    expect(screen.getByTestId('month-efficiency')).toHaveTextContent(`${text} at the wall`);
    const card = screen.getByTestId('month-summary');
    expect(card).toHaveTextContent('Wall-side energy for recorded charging only');
    expect(card).toHaveTextContent(`over ${km.toLocaleString('en-GB')} km`);
    expect(screen.queryByTestId('efficiency-hint')).toBeNull();
  });

  it('shows "not enough odometer data" when the status says so, with what it needs', () => {
    renderMonth(month({ efficiency: EFFICIENCY_NONE }));
    expect(screen.getByTestId('month-efficiency')).toHaveTextContent('not enough odometer data');
    expect(screen.getByTestId('month-efficiency')).not.toHaveTextContent(/\d\.\d/);
    expect(screen.getByTestId('efficiency-hint')).toHaveTextContent('at least 300 km apart');
    expect(screen.queryByTestId('coverage-note')).toBeNull();
    expect(screen.queryByTestId('coverage-warning')).toBeNull();
  });

  it('adds the coverage note, and a warning only when charging expenses fall in the span', () => {
    const { unmount } = render(
      <MemoryRouter>
        <ul>
          <MonthSummary month={month()} />
        </ul>
      </MemoryRouter>,
    );
    expect(screen.getByTestId('coverage-note')).toHaveTextContent('same span: 0');
    expect(screen.queryByTestId('coverage-warning')).toBeNull();
    unmount();

    renderMonth(
      month({
        efficiency: {
          status: 'ok',
          wh_per_100_km: 21_000,
          distance_km: 2000,
          energy_wh: 420_000,
          coverage: { charging_expenses: 2, charging_expenses_energy_wh: 45_500 },
        },
      }),
    );
    expect(screen.getByTestId('coverage-note')).toHaveTextContent('same span: 2');
    expect(screen.getByTestId('coverage-note')).toHaveTextContent('45.500 kWh');
    expect(screen.getByTestId('coverage-note')).toHaveTextContent('not added');
    expect(screen.getByTestId('coverage-warning')).toHaveTextContent(
      'Public charges are not part of this figure',
    );
    // The figure itself is still shown.
    expect(screen.getByTestId('month-efficiency')).toHaveTextContent('21.0 at the wall');
  });

  it('shows the summary cards of every month on the page, newest first', async () => {
    charging.sessions = [session()];
    charging.summary = {
      currency: 'MYR',
      months: [
        month({
          month: '2026-12',
          efficiency: EFFICIENCY_NONE,
          estimated_cost_minor: null,
          uncosted_sessions: 3,
        }),
        month({ month: '2026-11' }),
      ],
    };
    open();
    render(<App />);
    const cards = await screen.findAllByTestId('month-summary');
    expect(cards.map((c) => within(c).getByRole('heading').textContent)).toEqual([
      'December 2026',
      'November 2026',
    ]);
    expect(cards[0]).toHaveTextContent('not enough odometer data');
    expect(cards[1]).toHaveTextContent('21.0 at the wall');
  });
});

describe('AC-122: only this API is called', () => {
  it('the list, summary and delete calls go to this API and nowhere else', async () => {
    charging.sessions = [session()];
    charging.summary = { currency: 'MYR', months: [month({ month: '2026-12', sessions: 1 })] };
    const trace = traceRequests();
    const user = open();
    render(<App />);
    await screen.findByTestId('charge-session');
    await user.click(screen.getByRole('button', { name: /^Delete 11 Dec/ }));
    await user.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Yes, delete' }),
    );
    await screen.findByTestId('charging-notice');
    expect(trace.length).toBeGreaterThan(3);
    for (const t of trace) {
      expect(t.host).toBe('localhost:3000'); // the app's own origin, where /api is served
      expect(t.path.startsWith('/api/v1/')).toBe(true);
    }
    expect(homeCharging(trace).map((t) => `${t.method} ${t.path}`)).toEqual(
      expect.arrayContaining([
        'GET /api/v1/charge-sessions/summary',
        'GET /api/v1/charge-sessions',
        `DELETE /api/v1/charge-sessions/${charging.deletes[0] ?? ''}`,
      ]),
    );
  });
});
