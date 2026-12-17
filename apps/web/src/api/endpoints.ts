import { assertUuid, request } from './client';
import type {
  ChargeSessionDeleted,
  ChargeSessionImport,
  ChargeSessionImportResult,
  ChargeSessionPage,
  ChargeSessionSummary,
  ChargingRate,
  ChargingRateCreate,
  ChargingRateList,
  ClaimEdit,
  CoverageEdit,
  WarrantyClaim,
  WarrantyClaimCreate,
  WarrantyClaimList,
  WarrantyCoverage,
  WarrantyCoverageCreate,
  WarrantyCoverageList,
  WarrantyTemplateList,
  Expense,
  ExpenseCreate,
  ExpenseEdit,
  ExpensePage,
  Reminder,
  ReminderCreate,
  ReminderList,
  ReminderTemplateList,
  ServiceCompleteIn,
  ServiceCompleteOut,
  ServiceRecord,
  ServiceRecordCreate,
  ServiceRecordPage,
  ServiceRecordPatch,
  ReminderEdit,
  TokenResponse,
  TyreEvent,
  TyreEventCreate,
  TyreEventEdit,
  TyreEventPage,
  Vehicle,
  VehicleInput,
} from './types';

export async function login(username: string, password: string, code = ''): Promise<TokenResponse> {
  const trimmed = code.trim();
  const { data } = await request<TokenResponse>({
    method: 'POST',
    path: '/auth/token',
    body: trimmed === '' ? { username, password } : { username, password, code: trimmed },
    auth: false,
  });
  return data;
}

export async function getVehicle(): Promise<Vehicle> {
  return (await request<Vehicle>({ method: 'GET', path: '/vehicle' })).data;
}

export async function putVehicle(vehicle: VehicleInput): Promise<Vehicle> {
  return (await request<Vehicle>({ method: 'PUT', path: '/vehicle', body: vehicle })).data;
}

export async function listServiceRecords(
  limit: number,
  cursor: string | null,
): Promise<ServiceRecordPage> {
  const q = new URLSearchParams({ limit: String(limit) });
  if (cursor !== null) q.set('cursor', cursor);
  return (
    await request<ServiceRecordPage>({ method: 'GET', path: `/service-records?${q.toString()}` })
  ).data;
}

const recordPath = (id: string) => `/service-records/${encodeURIComponent(assertUuid(id))}`;

export async function getServiceRecord(id: string): Promise<ServiceRecord> {
  return (await request<ServiceRecord>({ method: 'GET', path: recordPath(id) })).data;
}

export async function createServiceRecord(body: ServiceRecordCreate): Promise<ServiceRecord> {
  return (await request<ServiceRecord>({ method: 'POST', path: '/service-records', body })).data;
}

export async function patchServiceRecord(
  id: string,
  body: ServiceRecordPatch,
): Promise<ServiceRecord> {
  return (await request<ServiceRecord>({ method: 'PATCH', path: recordPath(id), body })).data;
}

export async function deleteServiceRecord(id: string): Promise<void> {
  await request({ method: 'DELETE', path: recordPath(id) });
}

/** Always asks for completed reminders too: the device keeps them all and filters locally. */
export async function listReminders(): Promise<ReminderList> {
  return (await request<ReminderList>({ method: 'GET', path: '/reminders?include_completed=true' }))
    .data;
}

const reminderPath = (id: string) => `/reminders/${encodeURIComponent(assertUuid(id))}`;

export async function createReminder(body: ReminderCreate): Promise<Reminder> {
  return (await request<Reminder>({ method: 'POST', path: '/reminders', body })).data;
}

export async function patchReminder(id: string, body: ReminderEdit): Promise<Reminder> {
  return (await request<Reminder>({ method: 'PATCH', path: reminderPath(id), body })).data;
}

/** Online only: records the service, completes the reminder and creates the next one. */
export async function completeService(
  id: string,
  body: ServiceCompleteIn,
): Promise<ServiceCompleteOut> {
  return (
    await request<ServiceCompleteOut>({
      method: 'POST',
      path: `${reminderPath(id)}/complete-service`,
      body,
    })
  ).data;
}

export async function deleteReminder(id: string): Promise<void> {
  await request({ method: 'DELETE', path: reminderPath(id) });
}

export async function listExpenses(limit: number, cursor: string | null): Promise<ExpensePage> {
  const q = new URLSearchParams({ limit: String(limit) });
  if (cursor !== null) q.set('cursor', cursor);
  return (await request<ExpensePage>({ method: 'GET', path: `/expenses?${q.toString()}` })).data;
}

export async function createExpense(body: ExpenseCreate): Promise<Expense> {
  return (await request<Expense>({ method: 'POST', path: '/expenses', body })).data;
}

const expensePath = (id: string) => `/expenses/${encodeURIComponent(assertUuid(id))}`;

export async function patchExpense(id: string, body: ExpenseEdit): Promise<Expense> {
  return (await request<Expense>({ method: 'PATCH', path: expensePath(id), body })).data;
}

export async function deleteExpense(id: string): Promise<void> {
  await request({ method: 'DELETE', path: expensePath(id) });
}

export async function listTyreEvents(limit: number, cursor: string | null): Promise<TyreEventPage> {
  const q = new URLSearchParams({ limit: String(limit) });
  if (cursor !== null) q.set('cursor', cursor);
  return (await request<TyreEventPage>({ method: 'GET', path: `/tyre-events?${q.toString()}` }))
    .data;
}

export async function createTyreEvent(body: TyreEventCreate): Promise<TyreEvent> {
  return (await request<TyreEvent>({ method: 'POST', path: '/tyre-events', body })).data;
}

const tyreEventPath = (id: string) => `/tyre-events/${encodeURIComponent(assertUuid(id))}`;

export async function patchTyreEvent(id: string, body: TyreEventEdit): Promise<TyreEvent> {
  return (await request<TyreEvent>({ method: 'PATCH', path: tyreEventPath(id), body })).data;
}

export async function deleteTyreEvent(id: string): Promise<void> {
  await request({ method: 'DELETE', path: tyreEventPath(id) });
}

export async function getReminderTemplates(): Promise<ReminderTemplateList> {
  return (await request<ReminderTemplateList>({ method: 'GET', path: '/reminder-templates' })).data;
}

export async function listCoverages(): Promise<WarrantyCoverageList> {
  return (await request<WarrantyCoverageList>({ method: 'GET', path: '/warranty-coverages' })).data;
}

export async function listClaims(): Promise<WarrantyClaimList> {
  return (await request<WarrantyClaimList>({ method: 'GET', path: '/warranty-claims' })).data;
}

export async function getWarrantyTemplates(): Promise<WarrantyTemplateList> {
  return (await request<WarrantyTemplateList>({ method: 'GET', path: '/warranty-templates' })).data;
}

const coveragePath = (id: string) => `/warranty-coverages/${encodeURIComponent(assertUuid(id))}`;
const claimPath = (id: string) => `/warranty-claims/${encodeURIComponent(assertUuid(id))}`;

export async function createCoverage(body: WarrantyCoverageCreate): Promise<WarrantyCoverage> {
  return (await request<WarrantyCoverage>({ method: 'POST', path: '/warranty-coverages', body }))
    .data;
}

export async function patchCoverage(id: string, body: CoverageEdit): Promise<WarrantyCoverage> {
  return (await request<WarrantyCoverage>({ method: 'PATCH', path: coveragePath(id), body })).data;
}

export async function deleteCoverage(id: string): Promise<void> {
  await request({ method: 'DELETE', path: coveragePath(id) });
}

export async function createClaim(body: WarrantyClaimCreate): Promise<WarrantyClaim> {
  return (await request<WarrantyClaim>({ method: 'POST', path: '/warranty-claims', body })).data;
}

export async function patchClaim(id: string, body: ClaimEdit): Promise<WarrantyClaim> {
  return (await request<WarrantyClaim>({ method: 'PATCH', path: claimPath(id), body })).data;
}

export async function deleteClaim(id: string): Promise<void> {
  await request({ method: 'DELETE', path: claimPath(id) });
}

// Home charger sessions and the home rate (FR-13, AC-109). Online only: nothing below is cached on
// the device or queued, so each call goes straight to the API and fails when there is no connection.

/** One batch of 1 to 200 sessions for one charger label. Idempotent per session. */
export async function importChargeSessions(
  body: ChargeSessionImport,
): Promise<ChargeSessionImportResult> {
  return (
    await request<ChargeSessionImportResult>({
      method: 'POST',
      path: '/charge-sessions/import',
      body,
    })
  ).data;
}

/** Newest first. `month` is `YYYY-MM`, the Asia/Kuala_Lumpur month of the start. */
export async function listChargeSessions(
  limit: number,
  cursor: string | null,
  month: string | null = null,
): Promise<ChargeSessionPage> {
  const q = new URLSearchParams({ limit: String(limit) });
  if (cursor !== null) q.set('cursor', cursor);
  if (month !== null) q.set('month', month);
  return (
    await request<ChargeSessionPage>({ method: 'GET', path: `/charge-sessions?${q.toString()}` })
  ).data;
}

export async function getChargeSessionSummary(): Promise<ChargeSessionSummary> {
  return (await request<ChargeSessionSummary>({ method: 'GET', path: '/charge-sessions/summary' }))
    .data;
}

const chargeSessionPath = (id: string) => `/charge-sessions/${encodeURIComponent(assertUuid(id))}`;

export async function deleteChargeSession(id: string): Promise<void> {
  await request({ method: 'DELETE', path: chargeSessionPath(id) });
}

/** Deletes every session. The API refuses it without `confirm=delete_all`. */
export async function deleteAllChargeSessions(): Promise<ChargeSessionDeleted> {
  return (
    await request<ChargeSessionDeleted>({
      method: 'DELETE',
      path: '/charge-sessions?confirm=delete_all',
    })
  ).data;
}

export async function listChargingRates(): Promise<ChargingRateList> {
  return (await request<ChargingRateList>({ method: 'GET', path: '/charging-rates' })).data;
}

/** Idempotent on `id`: a replay of the same body is 200, a different body or date is 409. */
export async function createChargingRate(body: ChargingRateCreate): Promise<ChargingRate> {
  return (await request<ChargingRate>({ method: 'POST', path: '/charging-rates', body })).data;
}

export async function deleteChargingRate(id: string): Promise<void> {
  await request({
    method: 'DELETE',
    path: `/charging-rates/${encodeURIComponent(assertUuid(id))}`,
  });
}
