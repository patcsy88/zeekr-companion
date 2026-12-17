// Public, types-only entry point. Everything here is erased at compile time.
// The source of truth is the FastAPI OpenAPI schema (see src/api.d.ts, generated).
// Do not import React, the DOM or any runtime code in this package.
import type { components, paths } from "./api";

export type { components, paths };

type Schemas = components["schemas"];

export type TokenRequest = Schemas["TokenRequest"];
export type TokenResponse = Schemas["TokenResponse"];

export type Vehicle = Schemas["VehicleOut"];
export type VehicleInput = Schemas["VehicleIn"];

export type ServiceRecord = Schemas["ServiceRecordOut"];
export type ServiceRecordCreate = Schemas["ServiceRecordCreate"];
export type ServiceRecordPatch = Schemas["ServiceRecordPatch"];
export type ServiceRecordPage = Schemas["ServiceRecordPage"];

export type Reminder = Schemas["ReminderOut"];
export type ReminderCreate = Schemas["ReminderCreate"];
export type ReminderPatch = Schemas["ReminderPatch"];
export type ReminderList = Schemas["ReminderList"];
export type ServiceCompleteIn = Schemas["ServiceCompleteIn"];
export type ServiceCompleteOut = Schemas["ServiceCompleteOut"];
export type ReminderKind = Reminder["kind"];
export type ReminderStatus = Reminder["status"];
export type CurrentOdometer = Schemas["CurrentOdometer"];
export type ReminderTemplate = Schemas["ReminderTemplate"];
export type ReminderTemplateList = Schemas["ReminderTemplateList"];
export type TemplateCheckpoint = Schemas["TemplateCheckpoint"];

export type Expense = Schemas["ExpenseOut"];
export type ExpenseCreate = Schemas["ExpenseCreate"];
export type ExpensePatch = Schemas["ExpensePatch"];
export type ExpensePage = Schemas["ExpensePage"];
export type ExpenseSummary = Schemas["ExpenseSummary"];
export type ExpenseCategoryTotal = Schemas["ExpenseCategoryTotal"];
export type ExpenseMonthTotal = Schemas["ExpenseMonthTotal"];
export type ExpenseCategory = Expense["category"];

export type ChargeSession = Schemas["ChargeSessionOut"];
export type ChargeSessionPage = Schemas["ChargeSessionPage"];
export type ChargeSessionImport = Schemas["ChargeSessionImport"];
export type ChargeSessionImportRow = Schemas["ChargeSessionImportRow"];
export type ChargeSessionImportResult = Schemas["ChargeSessionImportResult"];
export type ChargeSessionChanged = Schemas["ChargeSessionChanged"];
export type ChargeSessionSummary = Schemas["ChargeSessionSummary"];
export type ChargeSessionMonth = Schemas["ChargeSessionMonth"];
export type ChargeSessionEfficiency = Schemas["ChargeSessionEfficiency"];
export type ChargeSessionCoverage = Schemas["ChargeSessionCoverage"];
export type ChargeSessionDeleted = Schemas["ChargeSessionDeleted"];
export type ChargingRate = Schemas["ChargingRateOut"];
export type ChargingRateCreate = Schemas["ChargingRateCreate"];
export type ChargingRateList = Schemas["ChargingRateList"];

export type TyreEvent = Schemas["TyreEventOut"];
export type TyreEventCreate = Schemas["TyreEventCreate"];
export type TyreEventPatch = Schemas["TyreEventPatch"];
export type TyreEventPage = Schemas["TyreEventPage"];
export type TyreKind = TyreEvent["kind"];
export type TyreWheel = TyreEvent["wheels"][number];

export type AdvisoryProposal = Schemas["AdvisoryProposalOut"];
export type AdvisoryProposalList = Schemas["AdvisoryProposalList"];
export type AdvisoryRun = Schemas["AdvisoryRunOut"];
export type AdvisoryStatus = Schemas["AdvisoryStatusOut"];
export type AdvisoryModelCallList = Schemas["AdvisoryModelCallList"];

export type LiveCard = Schemas["LiveCardOut"];
export type LiveHistory = Schemas["LiveHistoryOut"];
export type LiveReadingItem = Schemas["LiveReadingItem"];
export type LiveDelete = Schemas["LiveDeleteOut"];

export type SentryCommandResult = Schemas["SentryCommandOut"];
export type SentryState = Schemas["SentryStateOut"];
export type GeofenceSettings = Schemas["GeofenceSettingsOut"];
export type GeofenceSettingsInput = Schemas["GeofenceSettingsIn"];
export type GeofenceOption = Schemas["GeofenceOptionOut"];
export type GeofenceMap = Schemas["GeofenceMapOut"];
export type CommandLog = Schemas["CommandLogOut"];
export type CommandLogItem = Schemas["CommandLogItem"];
export type AutoSentry = Schemas["AutoSentryOut"];
export type AutoSentryInput = Schemas["AutoSentryIn"];
export type PushConfig = Schemas["PushConfigOut"];
export type PushDevices = Schemas["PushDevicesOut"];
export type PushTest = Schemas["PushTestOut"];

/** Error body returned for every non-2xx response under /api. */
export type ApiErrorResponse = Schemas["ErrorResponse"];
export type ApiError = Schemas["ErrorBody"];
export type ApiErrorDetail = Schemas["ErrorDetail"];
export type ApiErrorCode = ApiError["code"];

/** HTTP statuses the contract defines for errors, and the code each one carries. */
export interface ErrorStatusCodes {
  400: "validation_error";
  401: "unauthenticated";
  404: "not_found";
  405: "method_not_allowed";
  409: "conflict";
  429: "rate_limited";
  500: "internal_error";
}
export type ApiErrorStatus = keyof ErrorStatusCodes;

/** 429 also carries a `Retry-After` header (seconds); it is not part of the JSON body. */
export interface RateLimitedResponse extends ApiErrorResponse {
  error: ApiError & { code: "rate_limited" };
}
