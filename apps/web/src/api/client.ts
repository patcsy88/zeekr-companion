import { expire, getToken } from '../auth/session';
import { reportReachable } from '../lib/connectivity';
import { isUuid } from '../lib/uuid';
import type { ApiErrorBody, FieldIssue } from './types';

const BASE = '/api/v1'; // relative: same origin, no CORS (ADR-002)
const TIMEOUT_MS = 15_000;

/** The API answered with an error status and the contract's error shape. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: FieldIssue[];
  readonly retryAfterSeconds: number | null;
  constructor(
    status: number,
    code: string,
    message: string,
    details: FieldIssue[] = [],
    retryAfterSeconds: number | null = null,
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
    this.retryAfterSeconds = retryAfterSeconds;
  }
}

/**
 * No usable answer from the API: the request failed, timed out, or something other than the API
 * answered (a proxy 502/503/504, an HTML page, plain text). Treated as "server unreachable".
 */
export class NetworkError extends Error {
  constructor(message = 'The server could not be reached.') {
    super(message);
    this.name = 'NetworkError';
  }
}

/** A request the client itself refused to make (a path outside the contract). Nothing was sent. */
export class ClientError extends Error {
  constructor(message: string) {
    super(message);
    this.name = 'ClientError';
  }
}

export interface RequestOptions {
  method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  path: string;
  body?: unknown;
  /** The login endpoint is the only call made without a token. */
  auth?: boolean;
  /** Only the Sentry command waits longer than the default: the server waits for the car. */
  timeoutMs?: number;
}

export interface ApiResult<T> {
  status: number;
  data: T;
}

const QUERY_RE = /^[A-Za-z0-9_.~%=&-]*$/;

/**
 * Only the contract's paths are allowed: /auth/token, /vehicle, /service-records, /reminders,
 * /reminder-templates, /expenses, /warranty-coverages, /warranty-claims, /warranty-templates and
 * the {uuid} forms of the three collections, with a plain query string on lists. The advisory
 * paths (ADR-008) and /live-vehicle and /live-vehicle/history (ADR-009) are allowed as well, and so are
 * /geofence/settings (Piece C), /geofence/map (AC-92), /vehicle/sentry, /vehicle/sentry/log, /vehicle/sentry/state and /vehicle/sentry/events (ADR-010), and /vehicle/sentry/auto (ADR-011),
 * and /push/config, /push/subscriptions and /push/test (ADR-014), and /notification-rules,
 * /notification-rules/options and /notification-rules/{uuid} (ADR-015), and the home charger
 * routes (FR-13): /charge-sessions, /charge-sessions/import, /charge-sessions/summary,
 * /charge-sessions/{uuid}, /charging-rates and /charging-rates/{uuid}.
 * Anything else (traversal, encoded slashes, other hosts) is refused before fetch is called.
 */
export function assertContractPath(path: string): void {
  const [pathname = '', query, ...extra] = path.split('?');
  const parts = pathname.split('/');
  if (parts[1] === 'advisory') {
    // Advisory (ADR-008): online only. Queries are allowed on the two lists.
    const sub = parts[2];
    const advisoryOk =
      extra.length === 0 &&
      parts[0] === '' &&
      ((parts.length === 3 && (sub === 'checks' || sub === 'status') && query === undefined) ||
        (parts.length === 3 &&
          (sub === 'proposals' || sub === 'model-calls') &&
          (query === undefined || QUERY_RE.test(query))) ||
        (parts.length === 4 && sub === 'proposals' && isUuid(parts[3]) && query === undefined));
    if (!advisoryOk) throw new ClientError('Refused a request outside the API contract.');
    return;
  }
  if (parts[1] === 'live-vehicle') {
    // Live vehicle card (ADR-009): online only. The history takes a plain query string.
    const liveOk =
      extra.length === 0 &&
      parts[0] === '' &&
      ((parts.length === 2 && query === undefined) ||
        (parts.length === 3 &&
          parts[2] === 'history' &&
          (query === undefined || QUERY_RE.test(query))));
    if (!liveOk) throw new ClientError('Refused a request outside the API contract.');
    return;
  }
  if (parts[1] === 'geofence') {
    // Geofence settings (Piece C): GET, PUT and DELETE on one path; the map (AC-92) is GET. No query.
    const geoOk =
      extra.length === 0 &&
      parts[0] === '' &&
      parts.length === 3 &&
      (parts[2] === 'settings' || parts[2] === 'map') &&
      query === undefined;
    if (!geoOk) throw new ClientError('Refused a request outside the API contract.');
    return;
  }
  if (parts[1] === 'push') {
    // Push (ADR-014): three fixed paths, no query.
    const pushOk =
      extra.length === 0 &&
      parts[0] === '' &&
      parts.length === 3 &&
      (parts[2] === 'config' || parts[2] === 'subscriptions' || parts[2] === 'test') &&
      query === undefined;
    if (!pushOk) throw new ClientError('Refused a request outside the API contract.');
    return;
  }
  if (parts[1] === 'notification-rules') {
    // Notification rules (ADR-015): the collection, the options, and one rule by id. No query.
    const rulesOk =
      extra.length === 0 &&
      parts[0] === '' &&
      query === undefined &&
      (parts.length === 2 || (parts.length === 3 && (parts[2] === 'options' || isUuid(parts[2]))));
    if (!rulesOk) throw new ClientError('Refused a request outside the API contract.');
    return;
  }
  if (parts[1] === 'charge-sessions' || parts[1] === 'charging-rates') {
    // Home charger sessions and the home rate (AC-109): online only, never queued or cached. Only
    // the sessions collection takes a query (month, limit, cursor, confirm=delete_all).
    const sub = parts[2];
    const sessionsOk =
      parts[1] === 'charge-sessions' &&
      ((parts.length === 2 && (query === undefined || QUERY_RE.test(query))) ||
        (parts.length === 3 &&
          query === undefined &&
          (sub === 'import' || sub === 'summary' || isUuid(sub))));
    const ratesOk =
      parts[1] === 'charging-rates' &&
      query === undefined &&
      (parts.length === 2 || (parts.length === 3 && isUuid(sub)));
    if (extra.length > 0 || parts[0] !== '' || !(sessionsOk || ratesOk)) {
      throw new ClientError('Refused a request outside the API contract.');
    }
    return;
  }
  if (parts[1] === 'vehicle' && parts[2] === 'sentry') {
    // The one command (ADR-010): POST /vehicle/sentry, and GET /vehicle/sentry/log with a limit.
    const sentryOk =
      extra.length === 0 &&
      parts[0] === '' &&
      ((parts.length === 3 && query === undefined) ||
        (parts.length === 4 &&
          parts[3] === 'log' &&
          (query === undefined || QUERY_RE.test(query))) ||
        (parts.length === 4 &&
          (parts[3] === 'state' || parts[3] === 'events' || parts[3] === 'auto') &&
          query === undefined));
    if (!sentryOk) throw new ClientError('Refused a request outside the API contract.');
    return;
  }
  const ok =
    extra.length === 0 &&
    parts[0] === '' &&
    ((parts.length === 2 &&
      (parts[1] === 'vehicle' ||
        parts[1] === 'auth' ||
        parts[1] === 'service-records' ||
        parts[1] === 'reminders' ||
        parts[1] === 'expenses' ||
        parts[1] === 'tyre-events' ||
        parts[1] === 'warranty-coverages' ||
        parts[1] === 'warranty-claims' ||
        parts[1] === 'warranty-templates' ||
        parts[1] === 'reminder-templates')) ||
      (parts.length === 3 && parts[1] === 'auth' && parts[2] === 'token') ||
      (parts.length === 4 &&
        parts[1] === 'reminders' &&
        isUuid(parts[2]) &&
        parts[3] === 'complete-service') ||
      (parts.length === 3 &&
        (parts[1] === 'service-records' ||
          parts[1] === 'reminders' ||
          parts[1] === 'expenses' ||
          parts[1] === 'tyre-events' ||
          parts[1] === 'warranty-coverages' ||
          parts[1] === 'warranty-claims') &&
        isUuid(parts[2])));
  const fullOk =
    ok &&
    (parts[1] !== 'auth' || parts[2] === 'token') &&
    (query === undefined ||
      ((parts[1] === 'service-records' ||
        parts[1] === 'reminders' ||
        parts[1] === 'expenses' ||
        parts[1] === 'tyre-events') &&
        parts.length === 2 &&
        QUERY_RE.test(query)));
  if (!fullOk) throw new ClientError('Refused a request outside the API contract.');
}

export function assertUuid(id: string): string {
  if (!isUuid(id)) throw new ClientError('Not a valid id.');
  return id;
}

function isErrorBody(v: unknown): v is ApiErrorBody {
  if (typeof v !== 'object' || v === null || !('error' in v)) return false;
  const e = v.error;
  return (
    typeof e === 'object' &&
    e !== null &&
    'code' in e &&
    typeof e.code === 'string' &&
    'message' in e &&
    typeof e.message === 'string'
  );
}

function parseRetryAfter(value: string | null): number | null {
  if (value === null) return null;
  const n = Number(value);
  return Number.isFinite(n) && n >= 0 ? Math.ceil(n) : null;
}

/** Something that is not the API answered: report the server as unreachable. */
function notFromApi(): never {
  reportReachable(false);
  throw new NetworkError();
}

export async function request<T = undefined>(opts: RequestOptions): Promise<ApiResult<T>> {
  assertContractPath(opts.path);
  const authed = opts.auth !== false;
  const headers: Record<string, string> = { Accept: 'application/json' };
  if (authed) {
    const token = getToken();
    if (token === null) {
      // No token: do not make a request that is certain to fail.
      throw new ApiError(401, 'unauthenticated', 'Sign in to continue.');
    }
    headers.Authorization = `Bearer ${token}`;
  }
  let body: string | undefined;
  if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json';
    body = JSON.stringify(opts.body);
  }

  let res: Response;
  try {
    res = await fetch(`${BASE}${opts.path}`, {
      method: opts.method,
      headers,
      body,
      cache: 'no-store',
      signal: AbortSignal.timeout(opts.timeoutMs ?? TIMEOUT_MS),
    });
  } catch {
    return notFromApi();
  }

  let parsed: unknown;
  let jsonOk = false;
  if (res.status !== 204) {
    try {
      parsed = await res.json();
      jsonOk = true;
    } catch {
      parsed = undefined;
    }
  }

  if (!res.ok) {
    // An error counts as the API's only if it has the contract's error shape. A proxy 502/503/504
    // (plain text or HTML), or any other body, means the API was not reached.
    if (!isErrorBody(parsed)) return notFromApi();
    reportReachable(true);
    if (res.status === 401 && authed) expire();
    const { code, message, details } = parsed.error;
    throw new ApiError(
      res.status,
      code,
      message,
      Array.isArray(details) ? details : [],
      parseRetryAfter(res.headers.get('Retry-After')),
    );
  }
  // A success counts only if it is a 204 or JSON (an HTML fallback page is not the API).
  if (res.status !== 204 && !jsonOk) return notFromApi();
  reportReachable(true);
  return { status: res.status, data: parsed as T };
}

/**
 * Opens the Sentry events stream (ADR-010) with the Bearer header, which `EventSource` cannot send.
 * The caller reads the body and aborts with the signal. A 401 ends the session like any request.
 */
export async function openSentryEvents(signal: AbortSignal): Promise<Response> {
  const path = '/vehicle/sentry/events';
  assertContractPath(path);
  const token = getToken();
  if (token === null) throw new ApiError(401, 'unauthenticated', 'Sign in to continue.');
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, {
      method: 'GET',
      headers: { Accept: 'text/event-stream', Authorization: `Bearer ${token}` },
      cache: 'no-store',
      signal,
    });
  } catch {
    throw new NetworkError();
  }
  if (res.status === 401) expire();
  const type = res.headers.get('content-type') ?? '';
  if (!res.ok || !type.startsWith('text/event-stream') || res.body === null) {
    throw new NetworkError();
  }
  return res;
}
