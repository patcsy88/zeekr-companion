"""Typed request and response models (contract: docs/architecture/api-contracts.md)."""

from __future__ import annotations

import datetime as dt
import re
import uuid
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    ValidationInfo,
    field_validator,
    model_validator,
)

from app.clock import now_utc, today_kl
from app.security import normalise_username

# Sanity bounds so out-of-range numbers are a 400 rather than a database error.
MAX_MONEY_MINOR = 10**12
MAX_ODOMETER_KM = 10_000_000

Money = Annotated[int, Field(strict=True, ge=0, le=MAX_MONEY_MINOR)]
Distance = Annotated[int, Field(strict=True, ge=0, le=MAX_ODOMETER_KM)]
# ISO 4217. Only MYR is accepted for now (contract amendment 2026-10-11).
Currency = Literal["MYR"]


def _to_utc(value: dt.datetime) -> dt.datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=dt.UTC)
    try:
        return value.astimezone(dt.UTC)
    except OverflowError:
        raise ValueError("is out of range") from None


UtcDateTime = Annotated[dt.datetime, AfterValidator(_to_utc)]


def _not_in_future(value: dt.date | None) -> dt.date | None:
    if value is not None and value > today_kl():
        raise ValueError("must not be in the future")
    return value


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    @field_validator("*", mode="after")
    @classmethod
    def _no_nul(cls, value: Any) -> Any:
        """PostgreSQL text cannot hold NUL; reject it as a 400 instead of a driver error."""
        if isinstance(value, str) and "\x00" in value:
            raise ValueError("must not contain NUL characters")
        return value


class _Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Errors (contract: "Error shape") --------------------------------------------------------


class ErrorDetail(BaseModel):
    field: str
    issue: str


class ErrorBody(BaseModel):
    code: Literal[
        "validation_error",
        "unauthenticated",
        "not_found",
        "method_not_allowed",
        "conflict",
        "rate_limited",
        "internal_error",
    ]
    message: str
    details: list[ErrorDetail]


class ErrorResponse(BaseModel):
    """Every error response under /api has this shape."""

    error: ErrorBody


# --- Authentication -------------------------------------------------------------------------


class TokenRequest(BaseModel):
    # Whitespace is significant in passwords, so no stripping here.
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=1024, repr=False)
    # Second factor (ADR-013): the app code or a recovery code. Ignored while MFA is off.
    code: str | None = Field(default=None, max_length=64, repr=False)

    @field_validator("username")
    @classmethod
    def _username(cls, value: str) -> str:
        return normalise_username(value)


class TokenResponse(BaseModel):
    access_token: str
    expires_in: int


# --- Vehicle --------------------------------------------------------------------------------


class VehicleIn(_Input):
    id: uuid.UUID | None = None
    model: str = Field(min_length=1, max_length=100)
    variant: str = Field(default="", max_length=100)
    drive: str = Field(default="AWD", min_length=1, max_length=20)
    steering: str = Field(default="RHD", min_length=1, max_length=20)
    registration: str | None = Field(default=None, max_length=20)
    vin: str | None = Field(default=None, min_length=17, max_length=17)
    purchase_date: dt.date | None = None
    purchase_price_minor: Money = 0
    currency: Currency = "MYR"
    tyre_spec: str | None = Field(default=None, max_length=200)


class VehicleOut(_Output):
    id: uuid.UUID
    model: str
    variant: str
    drive: str
    steering: str
    registration: str | None
    vin: str | None
    purchase_date: dt.date | None
    purchase_price_minor: int
    currency: str
    tyre_spec: str | None


# --- Service records ------------------------------------------------------------------------


class ServiceRecordCreate(_Input):
    id: uuid.UUID
    date: dt.date
    odometer: Distance
    provider: str | None = Field(default=None, max_length=200)
    description: str = Field(min_length=1, max_length=500)
    cost_minor: Money
    currency: Currency = "MYR"
    notes: str | None = Field(default=None, max_length=5000)

    _check_date = field_validator("date")(_not_in_future)


class ServiceRecordPatch(_Input):
    """Partial update. Omitted fields are unchanged; `provider` and `notes` may be set to null."""

    date: dt.date | None = None
    odometer: Distance | None = None
    provider: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, min_length=1, max_length=500)
    cost_minor: Money | None = None
    currency: Currency | None = None
    notes: str | None = Field(default=None, max_length=5000)

    _check_date = field_validator("date")(_not_in_future)

    @field_validator("date", "odometer", "description", "cost_minor", "currency", mode="before")
    @classmethod
    def _not_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("must not be null")
        return value


class ServiceRecordOut(_Output):
    id: uuid.UUID
    date: dt.date
    odometer: int
    provider: str | None
    description: str
    cost_minor: int
    currency: str
    notes: str | None
    created_at: UtcDateTime
    updated_at: UtcDateTime


class ServiceRecordPage(BaseModel):
    items: list[ServiceRecordOut]
    next_cursor: str | None


# --- Reminders ------------------------------------------------------------------------------

ReminderKind = Literal["service", "insurance_renewal", "road_tax_renewal"]
MIN_DUE_DATE = dt.date(2000, 1, 1)
MAX_DUE_DATE = dt.date(2200, 12, 31)
MAX_REMINDERS = 500
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _due_date_in_range(value: dt.date | None) -> dt.date | None:
    if value is not None and not (MIN_DUE_DATE <= value <= MAX_DUE_DATE):
        raise ValueError("must be between 2000-01-01 and 2200-12-31")
    return value


def _date_string_only(value: Any) -> Any:
    """A JSON number is not a date (pydantic would read an int as a Unix timestamp)."""
    if isinstance(value, bool | int | float):
        raise ValueError("must be a date in YYYY-MM-DD format")
    if isinstance(value, str) and not _DATE_RE.fullmatch(value):
        raise ValueError("must be a date in YYYY-MM-DD format")
    return value


StrictDate = Annotated[dt.date, BeforeValidator(_date_string_only)]


def _digits_only(value: Any) -> Any:
    """A page size is plain digits: no '1.0', no padding, no sign."""
    if isinstance(value, str) and not re.fullmatch(r"[0-9]{1,6}", value):
        raise ValueError("must be a whole number")
    return value


def _page_limit_range(value: int) -> int:
    if not 1 <= value <= 100:
        raise ValueError("must be between 1 and 100")
    return value


PageLimit = Annotated[int, BeforeValidator(_digits_only), AfterValidator(_page_limit_range)]


MAX_RENEWAL_MINOR = 100_000_000
RenewalMoney = Annotated[int, Field(strict=True, ge=0, le=MAX_RENEWAL_MINOR)]
CoverType = Literal["comprehensive", "third_party", "third_party_fire_theft"]


class ReminderCreate(_Input):
    id: uuid.UUID
    kind: ReminderKind
    title: str = Field(min_length=1, max_length=200)
    due_date: StrictDate | None = None
    due_odometer: Distance | None = None
    notes: str | None = Field(default=None, max_length=5000)
    template_ref: str | None = Field(default=None, max_length=100)
    insurer: str | None = Field(default=None, min_length=1, max_length=200)
    cover_type: CoverType | None = None
    premium_minor: RenewalMoney | None = None
    insurer_phone: str | None = Field(default=None, min_length=1, max_length=30)
    amount_minor: RenewalMoney | None = None

    _check_due_date = field_validator("due_date")(_due_date_in_range)


class ReminderPatch(_Input):
    """Partial update. `kind` and `title` may not be null; the others may be set to null.

    `status`, `overdue_by` and `template_ref` are not accepted (extra=forbid).
    """

    kind: ReminderKind | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    due_date: StrictDate | None = None
    due_odometer: Distance | None = None
    notes: str | None = Field(default=None, max_length=5000)
    completed_on: StrictDate | None = None
    insurer: str | None = Field(default=None, min_length=1, max_length=200)
    cover_type: CoverType | None = None
    premium_minor: RenewalMoney | None = None
    insurer_phone: str | None = Field(default=None, min_length=1, max_length=30)
    amount_minor: RenewalMoney | None = None

    _check_due_date = field_validator("due_date")(_due_date_in_range)
    _check_completed_on = field_validator("completed_on")(_not_in_future)

    @field_validator("kind", "title", mode="before")
    @classmethod
    def _not_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("must not be null")
        return value


class ServiceCompleteIn(_Input):
    """Complete a service reminder: records the service and creates the next reminder."""

    record_id: uuid.UUID
    next_id: uuid.UUID
    date: StrictDate
    odometer: Distance
    provider: str | None = Field(default=None, max_length=200)
    description: str | None = Field(default=None, min_length=1, max_length=500)
    cost_minor: Money = 0
    notes: str | None = Field(default=None, max_length=5000)

    _check_date = field_validator("date")(_not_in_future)


class ReminderOut(BaseModel):
    id: uuid.UUID
    kind: ReminderKind
    title: str
    due_date: dt.date | None
    due_odometer: int | None
    notes: str | None
    completed_on: dt.date | None
    template_ref: str | None
    insurer: str | None
    cover_type: CoverType | None
    premium_minor: int | None
    insurer_phone: str | None
    amount_minor: int | None
    status: Literal["upcoming", "overdue", "completed"]
    overdue_by: list[Literal["date", "odometer"]]
    created_at: UtcDateTime
    updated_at: UtcDateTime


class ServiceCompleteOut(BaseModel):
    service_record: ServiceRecordOut
    reminder: ReminderOut
    next_reminder: ReminderOut | None


class CurrentOdometer(BaseModel):
    km: int
    source: Literal["latest_service_record", "live_reading"]
    service_record_id: uuid.UUID | None
    date: dt.date


class ReminderList(BaseModel):
    items: list[ReminderOut]
    current_odometer: CurrentOdometer | None


class TemplateSource(BaseModel):
    title: str
    url: str
    research_ref: str
    status: Literal["verified"]
    retrieved: dt.date


class TemplateInterval(BaseModel):
    km: int
    months: int
    rule: str


class TemplateCheckpoint(BaseModel):
    number: int
    km: int
    months: int
    work_items: list[str]
    work_items_stated: bool


class ReminderTemplate(BaseModel):
    id: str
    version: int
    name: str
    kind: ReminderKind
    source: TemplateSource
    caveat: str
    interval: TemplateInterval
    baseline_required: bool
    checkpoints: list[TemplateCheckpoint]


class ReminderTemplateList(BaseModel):
    items: list[ReminderTemplate]


# --- Expenses -------------------------------------------------------------------------------

ExpenseCategory = Literal[
    "charging",
    "insurance",
    "road_tax",
    "parking",
    "tolls",
    "tyres",
    "accessories",
    "cleaning",
    "fines",
    "warranty",
    "other",
]
MIN_EXPENSE_DATE = dt.date(2000, 1, 1)
MAX_EXPENSES = 5000
ExpenseAmount = Annotated[int, Field(strict=True, ge=1, le=MAX_MONEY_MINOR)]
MAX_ENERGY_WH = 1_000_000
EnergyWh = Annotated[int, Field(strict=True, ge=1, le=MAX_ENERGY_WH)]


def _expense_date(value: dt.date | None) -> dt.date | None:
    if value is not None and value < MIN_EXPENSE_DATE:
        raise ValueError("must be on or after 2000-01-01")
    return _not_in_future(value)


def _blank_to_none(value: str | None) -> str | None:
    """Notes that are empty after trimming mean 'no notes': one state, stored as null."""
    return None if value is not None and value == "" else value


class ExpenseCreate(_Input):
    id: uuid.UUID
    date: StrictDate
    category: ExpenseCategory
    amount_minor: ExpenseAmount
    currency: Currency = "MYR"
    notes: str | None = Field(default=None, max_length=5000)
    energy_wh: EnergyWh | None = None

    _check_date = field_validator("date")(_expense_date)
    _blank_notes = field_validator("notes")(_blank_to_none)


class ExpensePatch(_Input):
    """Partial update. Omitted fields are unchanged; only `notes` may be set to null."""

    date: StrictDate | None = None
    category: ExpenseCategory | None = None
    amount_minor: ExpenseAmount | None = None
    currency: Currency | None = None
    notes: str | None = Field(default=None, max_length=5000)
    energy_wh: EnergyWh | None = None

    _check_date = field_validator("date")(_expense_date)
    _blank_notes = field_validator("notes")(_blank_to_none)

    @field_validator("date", "category", "amount_minor", "currency", mode="before")
    @classmethod
    def _not_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("must not be null")
        return value


class ExpenseOut(_Output):
    id: uuid.UUID
    date: dt.date
    category: ExpenseCategory
    amount_minor: int
    currency: str
    notes: str | None
    energy_wh: int | None
    created_at: UtcDateTime
    updated_at: UtcDateTime


class ExpensePage(BaseModel):
    items: list[ExpenseOut]
    next_cursor: str | None


class ExpenseCategoryTotal(BaseModel):
    category: ExpenseCategory
    total_minor: int
    count: int


class ExpenseMonthTotal(BaseModel):
    month: str
    total_minor: int
    count: int


class ExpenseSummary(BaseModel):
    currency: Literal["MYR"]
    total_minor: int
    count: int
    by_category: list[ExpenseCategoryTotal]
    by_month: list[ExpenseMonthTotal]


# --- Tyre events (FR-9, approved 2026-11-08) ------------------------------------------------

TyreKind = Literal["replace", "rotate", "repair", "alignment", "balancing"]
TyreWheel = Literal["driver_front", "passenger_front", "driver_rear", "passenger_rear"]
WHEEL_ORDER: tuple[str, ...] = ("driver_front", "passenger_front", "driver_rear", "passenger_rear")
MAX_TYRE_EVENTS = 1000
TYRE_ONLY_FIELDS = ("brand", "model", "size")


def _wheels(value: list[str] | None) -> list[str] | None:
    """1 to 4 wheels, no repeats, returned in the fixed order so replays compare equal."""
    if value is None:
        return None
    if not 1 <= len(value) <= 4:
        raise ValueError("must hold 1 to 4 wheels")
    if len(set(value)) != len(value):
        raise ValueError("must not repeat a wheel")
    return sorted(value, key=WHEEL_ORDER.index)


Wheels = Annotated[list[TyreWheel], AfterValidator(_wheels)]


class TyreEventCreate(_Input):
    id: uuid.UUID
    date: StrictDate
    kind: TyreKind
    wheels: Wheels
    odometer: Distance
    brand: str | None = Field(default=None, max_length=100)
    model: str | None = Field(default=None, max_length=100)
    size: str | None = Field(default=None, max_length=50)
    cost_minor: Money | None = None
    currency: Currency = "MYR"
    shop: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=5000)

    _check_date = field_validator("date")(_expense_date)
    _blank = field_validator("brand", "model", "size", "shop", "notes")(_blank_to_none)


class TyreEventPatch(_Input):
    """Partial update. Omitted fields are unchanged. `date`, `kind`, `wheels`, `odometer` and
    `currency` may not be null."""

    date: StrictDate | None = None
    kind: TyreKind | None = None
    wheels: Wheels | None = None
    odometer: Distance | None = None
    brand: str | None = Field(default=None, max_length=100)
    model: str | None = Field(default=None, max_length=100)
    size: str | None = Field(default=None, max_length=50)
    cost_minor: Money | None = None
    currency: Currency | None = None
    shop: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=5000)

    _check_date = field_validator("date")(_expense_date)
    _blank = field_validator("brand", "model", "size", "shop", "notes")(_blank_to_none)

    @field_validator("date", "kind", "wheels", "odometer", "currency", mode="before")
    @classmethod
    def _not_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("must not be null")
        return value


class TyreEventOut(_Output):
    id: uuid.UUID
    date: dt.date
    kind: TyreKind
    wheels: list[TyreWheel]
    odometer: int
    brand: str | None
    model: str | None
    size: str | None
    cost_minor: int | None
    currency: str
    shop: str | None
    notes: str | None
    created_at: UtcDateTime
    updated_at: UtcDateTime


class TyreEventPage(BaseModel):
    items: list[TyreEventOut]
    next_cursor: str | None
    current_odometer: CurrentOdometer | None


# --- Warranty -------------------------------------------------------------------------------

ProviderType = Literal["factory", "extended"]
SourceKind = Literal["owner_entered", "template"]
VerificationStatus = Literal["confirmed", "proposed", "unverified"]
ClaimStatus = Literal["submitted", "approved", "rejected", "completed"]
CoverageStatus = Literal["not_started", "active", "expiring_soon", "expired"]
MAX_WARRANTY_COVERAGES = 50
MAX_WARRANTY_CLAIMS = 500
MAX_KM_LIMIT = 10_000_000
KmLimit = Annotated[int, Field(strict=True, ge=1, le=MAX_KM_LIMIT)]
CostCovered = Annotated[int, Field(strict=True, ge=0, le=MAX_MONEY_MINOR)]


class WarrantyCoverageCreate(_Input):
    id: uuid.UUID
    name: str = Field(min_length=1, max_length=200)
    provider_type: ProviderType
    start_date: StrictDate
    end_date: StrictDate | None = None
    km_limit: KmLimit | None = None
    notes: str | None = Field(default=None, max_length=5000)
    source_kind: SourceKind = "owner_entered"
    verification_status: VerificationStatus = "unverified"
    source_note: str | None = Field(default=None, max_length=200)
    template_ref: str | None = Field(default=None, max_length=100)

    _check_start = field_validator("start_date")(_due_date_in_range)
    _check_end = field_validator("end_date")(_due_date_in_range)
    _blank = field_validator("notes", "source_note", "template_ref")(_blank_to_none)


class WarrantyCoveragePatch(_Input):
    """Partial update. `end_date`, `km_limit`, `notes` and `source_note` may be set to null.

    `source_kind`, `template_ref` and the computed fields are not accepted (extra=forbid).
    """

    name: str | None = Field(default=None, min_length=1, max_length=200)
    provider_type: ProviderType | None = None
    start_date: StrictDate | None = None
    end_date: StrictDate | None = None
    km_limit: KmLimit | None = None
    notes: str | None = Field(default=None, max_length=5000)
    verification_status: VerificationStatus | None = None
    source_note: str | None = Field(default=None, max_length=200)

    _check_start = field_validator("start_date")(_due_date_in_range)
    _check_end = field_validator("end_date")(_due_date_in_range)
    _blank = field_validator("notes", "source_note")(_blank_to_none)

    @field_validator("name", "provider_type", "start_date", "verification_status", mode="before")
    @classmethod
    def _not_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("must not be null")
        return value


class WarrantyCoverageOut(BaseModel):
    id: uuid.UUID
    name: str
    provider_type: ProviderType
    start_date: dt.date
    end_date: dt.date | None
    km_limit: int | None
    notes: str | None
    source_kind: SourceKind
    verification_status: VerificationStatus
    source_note: str | None
    template_ref: str | None
    status: CoverageStatus
    expired_by: list[Literal["date", "odometer"]]
    expiring_soon_by: list[Literal["date", "odometer"]]
    claim_count: int
    created_at: UtcDateTime
    updated_at: UtcDateTime


class WarrantyCoverageList(BaseModel):
    items: list[WarrantyCoverageOut]
    current_odometer: CurrentOdometer | None


class WarrantyClaimCreate(_Input):
    id: uuid.UUID
    coverage_id: uuid.UUID
    date: StrictDate
    odometer: Distance
    description: str = Field(min_length=1, max_length=500)
    status: ClaimStatus
    cost_covered_minor: CostCovered | None = None
    currency: Currency = "MYR"
    notes: str | None = Field(default=None, max_length=5000)

    _check_date = field_validator("date")(_expense_date)
    _blank = field_validator("notes")(_blank_to_none)


class WarrantyClaimPatch(_Input):
    """Partial update. Only `cost_covered_minor` and `notes` may be set to null.

    `coverage_id` cannot be changed (extra=forbid).
    """

    date: StrictDate | None = None
    odometer: Distance | None = None
    description: str | None = Field(default=None, min_length=1, max_length=500)
    status: ClaimStatus | None = None
    cost_covered_minor: CostCovered | None = None
    currency: Currency | None = None
    notes: str | None = Field(default=None, max_length=5000)

    _check_date = field_validator("date")(_expense_date)
    _blank = field_validator("notes")(_blank_to_none)

    @field_validator("date", "odometer", "description", "status", "currency", mode="before")
    @classmethod
    def _not_null(cls, value: Any) -> Any:
        if value is None:
            raise ValueError("must not be null")
        return value


class WarrantyClaimOut(_Output):
    id: uuid.UUID
    coverage_id: uuid.UUID
    date: dt.date
    odometer: int
    description: str
    status: ClaimStatus
    cost_covered_minor: int | None
    currency: str
    notes: str | None
    created_at: UtcDateTime
    updated_at: UtcDateTime


class WarrantyClaimList(BaseModel):
    items: list[WarrantyClaimOut]


class WarrantyTemplateSource(BaseModel):
    title: str
    url: str
    research_ref: str
    status: Literal["verified"]
    retrieved: dt.date


class WarrantyTemplateItem(BaseModel):
    key: str
    name: str
    months: int | None
    km: int | None
    research_ref: str
    enter_manually: bool = False


class WarrantyTemplate(BaseModel):
    id: str
    version: int
    name: str
    source: WarrantyTemplateSource
    caveat: str
    baseline_required: bool
    items: list[WarrantyTemplateItem]


class WarrantyTemplateList(BaseModel):
    items: list[WarrantyTemplate]


# --- Advisory agents (ADR-008) --------------------------------------------------------------

AdvisoryCondition = Literal[
    "date_vs_km_warranty",
    "date_vs_km_service",
    "charging_cost_drift",
    "sentry_off_outside_geofence",
]
ProposalStatus = Literal["proposed", "accepted", "dismissed", "closed"]
ExplanationStatus = Literal["model", "unavailable", "disabled", "limit_reached", "invalid_output"]
ModelRunStatus = Literal["used", "disabled", "unavailable", "limit_reached"]


class AdvisorySourceRef(BaseModel):
    kind: Literal["warranty_coverage", "reminder", "expense"]
    id: uuid.UUID


class AdvisorySuggestion(BaseModel):
    kind: Literal["review_reminder"]
    title: str
    due_date: dt.date | None
    due_odometer: int | None


class AdvisoryProvenance(BaseModel):
    rule_version: int
    prompt_version: int | None
    model_id: str | None


class AdvisoryProposalOut(BaseModel):
    id: uuid.UUID
    condition: AdvisoryCondition
    status: ProposalStatus
    inputs: dict[str, int | str]
    source_refs: list[AdvisorySourceRef]
    explanation: str | None
    explanation_status: ExplanationStatus
    urgency: Literal["low", "normal", "high"] | None
    suggestion: AdvisorySuggestion | None
    provenance: AdvisoryProvenance
    created_at: UtcDateTime
    updated_at: UtcDateTime
    decided_at: UtcDateTime | None


class AdvisoryProposalList(BaseModel):
    items: list[AdvisoryProposalOut]


class AdvisoryDecision(_Input):
    status: Literal["accepted", "dismissed"]


class AdvisorySkipped(BaseModel):
    condition: AdvisoryCondition
    reason: Literal["not_enough_data"]


class AdvisoryModelRun(BaseModel):
    status: ModelRunStatus
    calls_this_month: int
    monthly_limit: int


class AdvisoryRunOut(BaseModel):
    created: list[AdvisoryProposalOut]
    unchanged: int
    skipped: list[AdvisorySkipped]
    model: AdvisoryModelRun


class AdvisoryStatusOut(BaseModel):
    model_enabled: bool
    model_id: str | None
    calls_this_month: int
    monthly_limit: int
    month: str


class AdvisoryModelCallOut(_Output):
    id: uuid.UUID
    proposal_id: uuid.UUID | None
    called_at: UtcDateTime
    model_id: str
    request_text: str
    response_text: str | None
    input_tokens: int | None
    output_tokens: int | None
    outcome: Literal["ok", "error", "invalid_output"]


class AdvisoryModelCallList(BaseModel):
    items: list[AdvisoryModelCallOut]


def _bounded_limit(maximum: int):  # type: ignore[no-untyped-def]
    def check(value: int) -> int:
        if not 1 <= value <= maximum:
            raise ValueError(f"must be between 1 and {maximum}")
        return value

    return check


ProposalLimit = Annotated[int, BeforeValidator(_digits_only), AfterValidator(_bounded_limit(200))]
ModelCallLimit = Annotated[int, BeforeValidator(_digits_only), AfterValidator(_bounded_limit(100))]


class LiveTyres(BaseModel):
    driver_front: int | None
    passenger_front: int | None
    driver_rear: int | None
    passenger_rear: int | None


class LiveIndicators(BaseModel):
    pre_climate_active: bool | None
    fragrance_active: bool | None
    overheat_protection_active: bool | None
    vtm_ts_active: bool | None
    engine_enable_running: bool | None
    sentry_active: bool | None


class LiveReadings(BaseModel):
    odometer_km: int | None
    battery_percent: float | None
    range_km: int | None
    plugged_in: bool | None
    charging: bool | None
    tyres_kpa: LiveTyres
    service_distance_km: int | None
    service_days: int | None
    battery_12v_volts: float | None
    tyres_celsius: LiveTyres
    indicators: LiveIndicators

    @classmethod
    def empty(cls) -> LiveReadings:
        return cls(
            odometer_km=None,
            battery_percent=None,
            range_km=None,
            plugged_in=None,
            charging=None,
            tyres_kpa=LiveTyres(
                driver_front=None, passenger_front=None, driver_rear=None, passenger_rear=None
            ),
            service_distance_km=None,
            service_days=None,
            battery_12v_volts=None,
            tyres_celsius=LiveTyres(
                driver_front=None, passenger_front=None, driver_rear=None, passenger_rear=None
            ),
            indicators=LiveIndicators(
                pre_climate_active=None,
                fragrance_active=None,
                overheat_protection_active=None,
                vtm_ts_active=None,
                engine_enable_running=None,
                sentry_active=None,
            ),
        )


class LiveCardOut(BaseModel):
    status: Literal["off", "ok", "unavailable", "paused"]
    interval_minutes: int
    served_from: Literal["zeekr", "cache"] | None
    observed_at: UtcDateTime | None
    received_at: UtcDateTime | None
    readings: LiveReadings
    # Live only, never stored (owner decision 2026-11-15). Set only when `status` is "ok" and it
    # comes from the same read as `observed_at`; otherwise null. Not in the history.
    central_locking: Literal["locked", "unlocked"] | None


class LiveReadingItem(LiveReadings):
    id: uuid.UUID
    observed_at: UtcDateTime
    received_at: UtcDateTime


class LiveHistoryOut(BaseModel):
    items: list[LiveReadingItem]
    interval_minutes: int
    retention_months: int


class LiveDeleteOut(BaseModel):
    deleted: int


LiveHistoryLimit = Annotated[
    int, BeforeValidator(_digits_only), AfterValidator(_bounded_limit(1000))
]


# --- Sentry command (ADR-010) -----------------------------------------------------------------


class SentryCommandIn(_Input):
    desired: Literal["on", "off"]


class SentryCommandOut(BaseModel):
    desired: Literal["on", "off"]
    sent: bool
    state_after: Literal["on", "off"] | None
    confirmed: bool


class SentryStateOut(BaseModel):
    state: Literal["on", "off"] | None
    at: UtcDateTime | None


class CommandLogItem(BaseModel):
    id: uuid.UUID
    created_at: UtcDateTime
    desired: Literal["on", "off"]
    source: Literal["manual", "auto"]
    result: Literal["sent", "refused", "failed", "skipped"]
    state_after: Literal["on", "off"] | None
    skip_reason: Literal["quiet_period", "host_off", "busy"] | None


class CommandLogOut(BaseModel):
    items: list[CommandLogItem]
    retention_months: int


CommandLogLimit = Annotated[int, BeforeValidator(_digits_only), AfterValidator(_bounded_limit(100))]


# Automatic Sentry on (ADR-011, approved 2026-11-06). The quiet period is 5 to 1440 whole minutes.
AUTO_QUIET_MIN = 5
AUTO_QUIET_MAX = 1440


class AutoSentryIn(_Input):
    enabled: Annotated[bool, Field(strict=True)]
    quiet_minutes: Annotated[int, Field(strict=True, ge=AUTO_QUIET_MIN, le=AUTO_QUIET_MAX)]


class AutoSentryRangeOut(BaseModel):
    min: int
    max: int


class AutoSentryLimitsOut(BaseModel):
    quiet_minutes: AutoSentryRangeOut


class AutoSentryOut(BaseModel):
    enabled: bool
    quiet_minutes: int
    host_allowed: bool
    can_enable: bool
    limits: AutoSentryLimitsOut


# Geofence settings (Piece C, approved 2026-11-05; vehicle states narrowed by the owner 2026-11-08).
# Gear is not a setting: the check needs P. Only these two usage modes can be picked; their labels
# are the public integration's and are not confirmed on the car.
USAGE_MODE_OPTIONS: tuple[tuple[int, str, bool], ...] = (
    (0, "Deep Sleep", False),
    (1, "Parked", False),
)
GEOFENCE_MAX_CODES = len(USAGE_MODE_OPTIONS)


def _code_list(allowed: tuple[tuple[int, str, bool], ...]):  # type: ignore[no-untyped-def]
    codes = {code for code, _, _ in allowed}

    def check(value: list[int]) -> list[int]:
        if not 1 <= len(value) <= GEOFENCE_MAX_CODES:
            raise ValueError(f"must hold 1 to {GEOFENCE_MAX_CODES} codes")
        if len(set(value)) != len(value):
            raise ValueError("must not repeat a code")
        if any(code not in codes for code in value):
            raise ValueError("holds a code that is not in the pick list")
        return sorted(value)

    return check


class GeofenceSettingsIn(_Input):
    radius_km: Annotated[float, Field(strict=True, gt=0, le=100, allow_inf_nan=False)]
    office_radius_km: Annotated[float, Field(strict=True, gt=0, le=100, allow_inf_nan=False)]
    interval_minutes: Annotated[int, Field(strict=True, ge=5, le=1440)]
    stale_minutes: Annotated[int, Field(strict=True, ge=1, le=30)]
    usage_mode_codes: Annotated[
        list[Annotated[int, Field(strict=True)]], AfterValidator(_code_list(USAGE_MODE_OPTIONS))
    ]

    @field_validator("radius_km", "office_radius_km", mode="after")
    @classmethod
    def _two_decimals(cls, value: float) -> float:
        rounded = round(value, 2)
        if rounded <= 0:
            raise ValueError("must be above 0")
        return rounded


class GeofenceValuesOut(BaseModel):
    radius_km: float
    office_radius_km: float
    interval_minutes: int
    stale_minutes: int
    usage_mode_codes: list[int]


class GeofenceSourcesOut(BaseModel):
    radius_km: Literal["saved", "env"]
    office_radius_km: Literal["saved", "env"]
    interval_minutes: Literal["saved", "env"]
    stale_minutes: Literal["saved", "env"]
    usage_mode_codes: Literal["saved", "env"]


class GeofenceOptionOut(BaseModel):
    code: int
    label: str
    verified: bool


class GeofenceLimitsOut(BaseModel):
    radius_km_max: float
    interval_minutes_min: int
    interval_minutes_max: int
    stale_minutes_min: int
    stale_minutes_max: int
    max_codes: int
    usage_mode_options: list[GeofenceOptionOut]


class GeofenceSettingsOut(BaseModel):
    settings: GeofenceValuesOut
    sources: GeofenceSourcesOut
    limits: GeofenceLimitsOut
    enabled: bool
    home_set: bool
    office_set: bool


class GeofenceCarOffsetOut(BaseModel):
    """The car's offset from home in km, rounded to 0.1 km. Never a coordinate."""

    east_km: float
    north_km: float


class GeofenceOfficeOut(BaseModel):
    """The office offset from home in km, rounded to 0.1 km, and its radius. Never a coordinate."""

    east_km: float
    north_km: float
    radius_km: float


class GeofenceMapOut(BaseModel):
    state: Literal["ok", "off", "home_not_set", "no_reading", "incomplete", "stale"]
    radius_km: float
    car: GeofenceCarOffsetOut | None
    outside: bool | None
    place: Literal["home", "office"] | None
    office: GeofenceOfficeOut | None
    observed_at: dt.datetime | None
    age_minutes: int | None
    stale: bool


PUSH_MAX_DEVICES = 5


class PushKeysIn(_Input):
    p256dh: Annotated[str, Field(strict=True, min_length=1, max_length=256)]
    auth: Annotated[str, Field(strict=True, min_length=1, max_length=256)]


def _https_url(value: str) -> str:
    if not value.startswith("https://") or len(value) <= len("https://"):
        raise ValueError("must be an https address")
    if any(ch.isspace() for ch in value):
        raise ValueError("must not contain spaces")
    return value


class PushSubscribeIn(_Input):
    endpoint: Annotated[
        str, Field(strict=True, min_length=1, max_length=2048), AfterValidator(_https_url)
    ]
    keys: PushKeysIn


class PushUnsubscribeIn(_Input):
    endpoint: Annotated[str, Field(strict=True, min_length=1, max_length=2048)]


class PushConfigOut(BaseModel):
    enabled: bool
    public_key: str | None
    devices: int
    max_devices: int


class PushDevicesOut(BaseModel):
    devices: int


class PushTestOut(BaseModel):
    sent: int
    failed: int


# Notification rules (ADR-015, approved 2026-11-21). The codes are fixed lists; the labels are in
# `app/services/notification_rules.py`. A rule holds only choices, never a reading.
RULE_MAX = 5
RULE_MAX_CONDITIONS = 4
RULE_COOLDOWN_MAX = 1440
RULE_COOLDOWN_DEFAULT = 10
RULE_RADIUS_MAX_KM = 100.0

VehicleStatusCode = Literal["0", "1", "2", "3", "4", "13"]
EngineStatusCode = Literal["engine-off", "engine-running", "ready", "charging"]
GearCode = Literal["0", "1", "2", "3"]
CentralLockingCode = Literal["1", "0"]
RuleMatch = Literal["all", "any"]
RuleMessage = Literal["central_locking", "rule_name", "matched_values"]
READING_FIELDS = ("central_locking", "battery_percent", "tyre_pressure", "battery_12v")
RuleOp = Literal["below", "above"]
BATTERY_PERCENT_RANGE = (0, 100)
TYRE_KPA_RANGE = (50, 500)
BATTERY_12V_RANGE = (6.0, 20.0)
RuleResult = Literal[
    "matched, sent",
    "matched, held by cooldown",
    "not matched",
    "no reading",
    "reading too old",
    "home not set",
    "push not set up",
    "not checked yet",
]


def _distinct(value: list[Any]) -> list[Any]:
    if len(set(value)) != len(value):
        raise ValueError("codes must not repeat")
    return value


class VehicleStatusCondition(_Input):
    field: Literal["vehicle_status"]
    codes: Annotated[
        list[VehicleStatusCode], Field(min_length=1, max_length=6), AfterValidator(_distinct)
    ]


class EngineStatusCondition(_Input):
    field: Literal["engine_status"]
    codes: Annotated[
        list[EngineStatusCode], Field(min_length=1, max_length=4), AfterValidator(_distinct)
    ]


class GearCondition(_Input):
    field: Literal["gear"]
    codes: Annotated[list[GearCode], Field(min_length=1, max_length=4), AfterValidator(_distinct)]


class CentralLockingCondition(_Input):
    field: Literal["central_locking"]
    codes: Annotated[
        list[CentralLockingCode], Field(min_length=1, max_length=2), AfterValidator(_distinct)
    ]


def _tenths(value: float) -> float:
    if abs(value * 10 - round(value * 10)) > 1e-9:
        raise ValueError("steps of 0.1")
    return value


class BatteryPercentCondition(_Input):
    field: Literal["battery_percent"]
    op: RuleOp
    value: Annotated[
        int,
        Field(strict=True, ge=BATTERY_PERCENT_RANGE[0], le=BATTERY_PERCENT_RANGE[1]),
    ]


class TyrePressureCondition(_Input):
    field: Literal["tyre_pressure"]
    op: RuleOp
    value: Annotated[int, Field(strict=True, ge=TYRE_KPA_RANGE[0], le=TYRE_KPA_RANGE[1])]


class Battery12vCondition(_Input):
    field: Literal["battery_12v"]
    op: RuleOp
    value: Annotated[
        float,
        Field(
            strict=True,
            ge=BATTERY_12V_RANGE[0],
            le=BATTERY_12V_RANGE[1],
            allow_inf_nan=False,
        ),
        AfterValidator(_tenths),
    ]


class LocationCondition(_Input):
    field: Literal["location"]
    where: Literal["outside", "inside"]
    radius_km: Annotated[
        float, Field(strict=True, gt=0, le=RULE_RADIUS_MAX_KM, allow_inf_nan=False)
    ]


RuleCondition = Annotated[
    VehicleStatusCondition
    | EngineStatusCondition
    | GearCondition
    | CentralLockingCondition
    | BatteryPercentCondition
    | TyrePressureCondition
    | Battery12vCondition
    | LocationCondition,
    Field(discriminator="field"),
]


class NotificationRuleIn(_Input):
    name: Annotated[str, Field(strict=True, min_length=1, max_length=60)]
    enabled: Annotated[bool, Field(strict=True)] = True
    match: RuleMatch = "all"
    message: RuleMessage = "central_locking"
    conditions: Annotated[list[RuleCondition], Field(min_length=1, max_length=RULE_MAX_CONDITIONS)]
    cooldown_minutes: Annotated[int, Field(strict=True, ge=0, le=RULE_COOLDOWN_MAX)] = (
        RULE_COOLDOWN_DEFAULT
    )

    @field_validator("conditions", mode="after")
    @classmethod
    def _each_field_once(cls, value: list[Any]) -> list[Any]:
        fields = [c.field for c in value]
        if len(set(fields)) != len(fields):
            raise ValueError("each field may appear once")
        return value

    @model_validator(mode="after")
    def _readings_to_show(self) -> NotificationRuleIn:
        if self.message == "matched_values" and not any(
            c.field in READING_FIELDS for c in self.conditions
        ):
            raise ValueError(
                "the matched readings need a central locking, battery, tyre or 12 V condition"
            )
        return self


class NotificationRuleOut(BaseModel):
    id: uuid.UUID
    name: str
    enabled: bool
    match: RuleMatch
    message: RuleMessage
    conditions: list[RuleCondition]
    cooldown_minutes: int
    last_matched: bool | None
    last_sent_at: UtcDateTime | None
    last_result: RuleResult


class RuleOptionOut(BaseModel):
    code: str
    label: str
    verified: bool


class RuleFieldOut(BaseModel):
    field: str
    name: str
    options: list[RuleOptionOut]


class RuleNumberOut(BaseModel):
    field: str
    name: str
    unit: str
    min: float
    max: float
    step: float
    verified: bool


class RuleLimitsOut(BaseModel):
    max_rules: int
    max_conditions: int
    cooldown_minutes_min: int
    cooldown_minutes_max: int
    cooldown_minutes_default: int
    radius_km_max: float


class NotificationRuleOptionsOut(BaseModel):
    fields: list[RuleFieldOut]
    numbers: list[RuleNumberOut]
    ops: list[RuleOptionOut]
    messages: list[RuleOptionOut]
    match: list[RuleOptionOut]
    limits: RuleLimitsOut
    push_ready: bool


# --- Home charger sessions, Phase A (FR-13, approved by the owner 2026-12-16) -----------------

MAX_CHARGE_SESSIONS = 20_000
MAX_CHARGING_RATES = 200
MAX_IMPORT_SESSIONS = 200
MAX_CHARGER_LABEL = 40
MIN_SESSION_TIME = dt.datetime(2000, 1, 1, tzinfo=dt.UTC)
SESSION_FUTURE_GRACE = dt.timedelta(minutes=5)
MIN_RATE_DATE = dt.date(2000, 1, 1)
MAX_RATE_CENTISEN = 100_000
MIN_REPORT_YEAR = 2000
MAX_REPORT_YEAR = 2200
_UTC_TIME_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?Z")
_YEAR_MONTH_RE = re.compile(r"([0-9]{4})-(0[1-9]|1[0-2])")

# Hundredths of a sen per kWh: 3,000 is 30.00 sen, 100,000 is RM 10.00.
RateCentisen = Annotated[int, Field(strict=True, ge=1, le=MAX_RATE_CENTISEN)]


def _utc_string_only(value: Any) -> Any:
    """A JSON number is not a time (pydantic would read an int as a Unix timestamp), and so is a
    zone other than Z or a padded string."""
    if not isinstance(value, str) or not _UTC_TIME_RE.fullmatch(value):
        raise ValueError("must be an ISO 8601 UTC time ending in Z, like 2026-12-16T13:30:00Z")
    return value


def _session_time_in_range(value: dt.datetime) -> dt.datetime:
    if value < MIN_SESSION_TIME:
        raise ValueError("must be on or after 2000-01-01T00:00:00Z")
    if value > now_utc() + SESSION_FUTURE_GRACE:
        raise ValueError("must not be more than 5 minutes in the future")
    return value


SessionTime = Annotated[
    dt.datetime, BeforeValidator(_utc_string_only), AfterValidator(_session_time_in_range)
]


def _rate_date(value: dt.date) -> dt.date:
    if value < MIN_RATE_DATE:
        raise ValueError("must be on or after 2000-01-01")
    return value


RateDate = Annotated[StrictDate, AfterValidator(_rate_date)]


def _year_month(value: str) -> str:
    match = _YEAR_MONTH_RE.fullmatch(value)
    if match is None or not MIN_REPORT_YEAR <= int(match[1]) <= MAX_REPORT_YEAR:
        raise ValueError("must be a month in YYYY-MM format, from 2000-01 to 2200-12")
    return value


# An Asia/Kuala_Lumpur calendar month, as `YYYY-MM`.
YearMonth = Annotated[str, AfterValidator(_year_month)]


class ChargeSessionImportRow(_Input):
    """One session of an import. Exactly these three keys: no serial number, cost or duration."""

    started_at: SessionTime
    ended_at: SessionTime
    energy_wh: EnergyWh

    @field_validator("ended_at", mode="after")
    @classmethod
    def _not_before_start(cls, value: dt.datetime, info: ValidationInfo) -> dt.datetime:
        started_at = info.data.get("started_at")
        if started_at is not None and value < started_at:
            raise ValueError("must not be before started_at")
        return value


class ChargeSessionImport(_Input):
    charger_label: Annotated[str, Field(strict=True, min_length=1, max_length=MAX_CHARGER_LABEL)]
    sessions: Annotated[
        list[ChargeSessionImportRow], Field(min_length=1, max_length=MAX_IMPORT_SESSIONS)
    ]


class ChargeSessionOut(BaseModel):
    id: uuid.UUID
    charger_label: str
    started_at: UtcDateTime
    ended_at: UtcDateTime
    energy_wh: int
    odometer_km_at_start: int | None
    # Both computed on every read from the rate in force on the Kuala Lumpur date of the start,
    # never stored. Null when no rate is in force.
    rate_centisen_per_kwh: int | None
    estimated_cost_minor: int | None
    created_at: UtcDateTime


class ChargeSessionPage(BaseModel):
    items: list[ChargeSessionOut]
    next_cursor: str | None


class ChargeSessionChanged(BaseModel):
    """A session already stored with the same charger label and start time but other values. It
    is reported and not written: the stored values are kept."""

    started_at: UtcDateTime
    stored_ended_at: UtcDateTime
    received_ended_at: UtcDateTime
    stored_energy_wh: int
    received_energy_wh: int


class ChargeSessionImportResult(BaseModel):
    created: int
    unchanged: int
    changed: list[ChargeSessionChanged]
    without_odometer: int


class ChargeSessionDeleted(BaseModel):
    deleted: int


class ChargeSessionCoverage(BaseModel):
    """Charging expenses with an energy figure in the month's span. Reported, not added in."""

    charging_expenses: int
    charging_expenses_energy_wh: int


class ChargeSessionEfficiency(BaseModel):
    """Wall-side Wh per 100 km for recorded charging. The other fields are null unless `status`
    is `ok`."""

    status: Literal["ok", "not_enough_odometer_data"]
    wh_per_100_km: int | None
    distance_km: int | None
    energy_wh: int | None
    coverage: ChargeSessionCoverage | None


class ChargeSessionMonth(BaseModel):
    month: str
    sessions: int
    energy_wh: int
    # The sum of the rounded costs of the sessions that have a rate in force. Null when none has.
    estimated_cost_minor: int | None
    uncosted_sessions: int
    efficiency: ChargeSessionEfficiency


class ChargeSessionSummary(BaseModel):
    currency: Literal["MYR"]
    months: list[ChargeSessionMonth]


class ChargingRateCreate(_Input):
    id: uuid.UUID
    effective_from: RateDate
    rate_centisen_per_kwh: RateCentisen


class ChargingRateOut(_Output):
    id: uuid.UUID
    effective_from: dt.date
    rate_centisen_per_kwh: int
    created_at: UtcDateTime


class ChargingRateList(BaseModel):
    items: list[ChargingRateOut]
