import { render, screen, waitFor, within } from '@testing-library/react';
import userEvent, { type UserEvent } from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { App } from '../src/App';
import { setToken } from '../src/auth/session';
import type { ChargingRate } from '../src/api/types';
import { isUuid } from '../src/lib/uuid';
import { klToday } from '../src/lib/dates';
import {
  charging,
  homeCharging,
  resetCharging,
  serveCharging,
  stopTracing,
  traceRequests,
} from './charging-helpers';
import { err, server } from './server';

const rate = (over: Partial<ChargingRate> = {}): ChargingRate => ({
  id: 'c0000000-0000-4000-8000-000000000001',
  effective_from: '2026-01-01',
  rate_centisen_per_kwh: 3000,
  created_at: '2026-12-17T00:00:00Z',
  ...over,
});

function open() {
  window.history.pushState(null, '', '/energy/charging/rate');
  setToken('tok-test', 3600);
  return userEvent.setup();
}

/** Fills the form. The date box is left alone when `from` is not given. */
async function fill(user: UserEvent, sen: string, from?: string) {
  const box = await screen.findByLabelText('Rate (sen per kWh)');
  await user.clear(box);
  if (sen !== '') await user.type(box, sen);
  if (from !== undefined) {
    const date = screen.getByLabelText('Effective from');
    await user.clear(date);
    if (from !== '') await user.type(date, from);
  }
}

const save = (user: UserEvent) => user.click(screen.getByRole('button', { name: 'Save rate' }));

beforeEach(() => {
  resetCharging();
  serveCharging();
});
afterEach(stopTracing);

describe('AC-119: the rate form', () => {
  it('starts empty: the app suggests no rate, and the date is today in Kuala Lumpur', async () => {
    const trace = traceRequests();
    open();
    render(<App />);
    expect(await screen.findByLabelText('Rate (sen per kWh)')).toHaveValue('');
    expect(screen.getByLabelText('Effective from')).toHaveValue(klToday());
    await screen.findByText('No rate set.');
    // The only thing fetched is the owner's own rate list: nothing is looked up.
    expect(homeCharging(trace).map((t) => `${t.method} ${t.path}`)).toEqual([
      'GET /api/v1/charging-rates',
    ]);
  });

  it('saves sen per kWh as integer hundredths of a sen with a client-made id', async () => {
    const user = open();
    render(<App />);
    await fill(user, '30.5', '2026-12-01');
    await save(user);
    expect(await screen.findByTestId('rate-notice')).toHaveTextContent('Rate saved.');
    expect(charging.ratePosts).toHaveLength(1);
    const [body] = charging.ratePosts;
    expect(Object.keys(body ?? {}).sort()).toEqual([
      'effective_from',
      'id',
      'rate_centisen_per_kwh',
    ]);
    expect(body).toMatchObject({ effective_from: '2026-12-01', rate_centisen_per_kwh: 3050 });
    expect(isUuid(body?.id)).toBe(true);
    const item = await screen.findByTestId('charging-rate');
    expect(item).toHaveTextContent('30.50 sen per kWh');
    // The box is cleared for the next entry.
    expect(screen.getByLabelText('Rate (sen per kWh)')).toHaveValue('');
  });

  it.each([
    ['0.01', 1],
    ['0.1', 10],
    ['30', 3000],
    ['999.99', 99_999],
    ['1000', 100_000],
    ['1000.00', 100_000],
  ])('accepts %s sen per kWh (%d)', async (text, centisen) => {
    const user = open();
    render(<App />);
    await fill(user, text, '2026-06-01');
    await save(user);
    await screen.findByTestId('rate-notice');
    expect(charging.ratePosts.map((p) => p.rate_centisen_per_kwh)).toEqual([centisen]);
  });

  it.each([
    ['0', 'more than 0'],
    ['0.00', 'more than 0'],
    ['1000.01', 'at most 1000'],
    ['5000', 'at most 1000'],
    ['30.001', 'at most 2 decimals'],
    ['30,5', 'at most 2 decimals'],
    ['-30', 'at most 2 decimals'],
    ['thirty', 'at most 2 decimals'],
    ['', 'Enter the rate'],
  ])('refuses "%s" and sends nothing', async (text, words) => {
    const user = open();
    render(<App />);
    await fill(user, text, '2026-06-01');
    await save(user);
    const box = screen.getByLabelText('Rate (sen per kWh)');
    expect(await screen.findByText(new RegExp(words))).toBeInTheDocument();
    expect(box).toHaveAttribute('aria-invalid', 'true');
    expect(charging.ratePosts).toEqual([]);
  });

  it('allows a date in the future and refuses a missing one or one before 2000', async () => {
    const user = open();
    render(<App />);
    await fill(user, '30', '2099-01-01');
    await save(user);
    await screen.findByTestId('rate-notice');
    expect(charging.ratePosts.map((p) => p.effective_from)).toEqual(['2099-01-01']);

    await fill(user, '31', '1999-12-31');
    await save(user);
    expect(await screen.findByText(/from 1 January 2000/)).toBeInTheDocument();
    await fill(user, '31', '');
    await save(user);
    expect(screen.getByText(/from 1 January 2000/)).toBeInTheDocument();
    expect(charging.ratePosts).toHaveLength(1);
  });

  it('says so when a rate already starts on that date', async () => {
    charging.rates = [rate({ effective_from: '2026-06-01' })];
    const user = open();
    render(<App />);
    await screen.findByTestId('charging-rate');
    await fill(user, '35', '2026-06-01');
    await save(user);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'A rate already starts on that date. Delete it first, or choose another date.',
    );
    expect(charging.rates).toHaveLength(1);
  });

  it('retries a failed save with the same id, and uses a new id once the values change', async () => {
    charging.ratePostFailures = [500, 500, 0];
    const user = open();
    render(<App />);
    await fill(user, '30', '2026-06-01');
    await save(user);
    expect(await screen.findByRole('alert')).toHaveTextContent('The server had a problem');
    await save(user); // the same values again: an exact replay if the first had reached the server
    await waitFor(() => {
      expect(charging.ratePosts).toHaveLength(2);
    });
    await fill(user, '31');
    await save(user);
    await screen.findByTestId('rate-notice');
    const [a, b, c] = charging.ratePosts;
    expect(b?.id).toBe(a?.id);
    expect(c?.id).not.toBe(a?.id);
    expect(c?.rate_centisen_per_kwh).toBe(3100);
    expect(charging.rates).toHaveLength(1);
  });

  it('shows the API error in words on a refused save', async () => {
    server.use(
      http.post('*/api/v1/charging-rates', () =>
        err(400, 'validation_error', 'Request failed validation.', [
          { field: 'rate_centisen_per_kwh', issue: 'must be at most 100000' },
        ]),
      ),
    );
    const user = open();
    render(<App />);
    await fill(user, '30', '2026-06-01');
    await save(user);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'rate_centisen_per_kwh: must be at most 100000',
    );
  });
});

describe('AC-119: the rate history', () => {
  it('lists the rates newest first and marks the one in force and one that starts later', async () => {
    charging.rates = [
      rate({
        id: 'c0000000-0000-4000-8000-000000000001',
        effective_from: '2020-01-01',
        rate_centisen_per_kwh: 2000,
      }),
      rate({
        id: 'c0000000-0000-4000-8000-000000000002',
        effective_from: '2099-01-01',
        rate_centisen_per_kwh: 4000,
      }),
      rate({
        id: 'c0000000-0000-4000-8000-000000000003',
        effective_from: '2021-01-01',
        rate_centisen_per_kwh: 3000,
      }),
    ];
    open();
    render(<App />);
    const items = await screen.findAllByTestId('charging-rate');
    expect(items.map((i) => i.textContent?.match(/\d+\.\d\d sen per kWh/)?.[0])).toEqual([
      '40.00 sen per kWh',
      '30.00 sen per kWh',
      '20.00 sen per kWh',
    ]);
    expect(items[0]).toHaveTextContent('starts later');
    expect(items[1]).toHaveTextContent('in force today');
    expect(items[2]).not.toHaveTextContent('in force today');
  });

  it('asks before deleting a rate; Cancel keeps it', async () => {
    charging.rates = [rate()];
    const user = open();
    render(<App />);
    await user.click(await screen.findByRole('button', { name: /^Delete the rate from/ }));
    const dialog = await screen.findByRole('alertdialog', { name: 'Delete this rate?' });
    expect(dialog).toHaveTextContent('30.00 sen per kWh');
    expect(dialog).toHaveTextContent('set a rate');
    await user.click(within(dialog).getByRole('button', { name: 'Cancel' }));
    await waitFor(() => {
      expect(screen.queryByRole('alertdialog')).not.toBeInTheDocument();
    });
    expect(charging.rateDeletes).toEqual([]);
    expect(screen.getAllByTestId('charging-rate')).toHaveLength(1);
  });

  it('deletes the rate after the confirmation and shows the empty state', async () => {
    charging.rates = [rate()];
    const user = open();
    render(<App />);
    await user.click(await screen.findByRole('button', { name: /^Delete the rate from/ }));
    await user.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Yes, delete' }),
    );
    expect(await screen.findByTestId('rate-notice')).toHaveTextContent('Rate deleted.');
    expect(charging.rateDeletes).toEqual([rate().id]);
    expect(await screen.findByText('No rate set.')).toBeInTheDocument();
  });

  it('treats "already deleted" (404) as done', async () => {
    charging.rates = [rate()];
    server.use(http.delete('*/api/v1/charging-rates/:id', () => err(404, 'not_found', 'Gone.')));
    const user = open();
    render(<App />);
    await user.click(await screen.findByRole('button', { name: /^Delete the rate from/ }));
    await user.click(
      within(await screen.findByRole('alertdialog')).getByRole('button', { name: 'Yes, delete' }),
    );
    expect(await screen.findByTestId('rate-notice')).toHaveTextContent('Rate deleted.');
  });
});

describe('AC-109: the rate page states', () => {
  it('shows the API error in words when the list cannot load', async () => {
    server.use(
      http.get('*/api/v1/charging-rates', () =>
        err(500, 'internal_error', 'Internal server error.'),
      ),
    );
    open();
    render(<App />);
    expect(await screen.findByRole('alert')).toHaveTextContent('The server had a problem');
    expect(screen.getByRole('button', { name: 'Save rate' })).toBeInTheDocument();
  });

  it('asks for the password again on a 401', async () => {
    server.use(http.get('*/api/v1/charging-rates', () => err(401, 'unauthenticated', 'Expired.')));
    open();
    render(<App />);
    expect(await screen.findByText(/Your session ended/)).toBeInTheDocument();
  });

  it('says it needs a connection when a request cannot reach the server, and queues nothing', async () => {
    server.use(http.get('*/api/v1/charging-rates', () => HttpResponse.error()));
    open();
    render(<App />);
    expect(await screen.findByText('Needs a connection.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Save rate' })).toBeNull();
    expect(charging.ratePosts).toEqual([]);
  });
});
