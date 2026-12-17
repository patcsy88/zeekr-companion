from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.errors import Unauthenticated
from app.repositories.advisory import AdvisoryRepository
from app.repositories.auto_sentry_settings import AutoSentrySettingsRepository
from app.repositories.car_command_log import CarCommandLogRepository
from app.repositories.charge_sessions import ChargeSessionRepository
from app.repositories.charging_rates import ChargingRateRepository
from app.repositories.expenses import ExpenseRepository
from app.repositories.geofence_settings import GeofenceSettingsRepository
from app.repositories.live_readings import LiveReadingRepository
from app.repositories.notification_rules import NotificationRuleRepository
from app.repositories.push_subscriptions import PushSubscriptionRepository
from app.repositories.reminders import ReminderRepository
from app.repositories.service_records import ServiceRecordRepository
from app.repositories.tyre_events import TyreEventRepository
from app.repositories.vehicle import VehicleRepository
from app.repositories.warranty import WarrantyClaimRepository, WarrantyCoverageRepository
from app.services.advisory import AdvisoryService
from app.services.auth import AuthService
from app.services.auto_sentry import AutoSentrySettingsService
from app.services.charge_sessions import ChargeSessionService
from app.services.charging_rates import ChargingRateService
from app.services.expenses import ExpenseService
from app.services.geofence_map import GeofenceMapService
from app.services.geofence_settings import GeofenceSettingsService
from app.services.live_vehicle import LiveVehicleService
from app.services.notification_rules import NotificationRuleService
from app.services.push import PushService
from app.services.reminders import ReminderService
from app.services.sentry_command import SentryCommandService
from app.services.service_records import ServiceRecordService
from app.services.tyre_events import TyreEventService
from app.services.vehicle import VehicleService
from app.services.warranty import WarrantyClaimService, WarrantyCoverageService


def get_session(request: Request) -> Iterator[Session]:
    with request.app.state.session_factory() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


def get_auth_service(request: Request) -> AuthService:
    service: AuthService = request.app.state.auth_service
    return service


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]


def require_auth(request: Request, auth: AuthServiceDep) -> None:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token or not auth.is_valid_token(token.strip()):
        raise Unauthenticated("Missing or invalid token.")


def get_vehicle_service(session: SessionDep) -> VehicleService:
    return VehicleService(VehicleRepository(session))


def get_service_record_service(session: SessionDep) -> ServiceRecordService:
    return ServiceRecordService(ServiceRecordRepository(session))


def get_reminder_service(request: Request, session: SessionDep) -> ReminderService:
    live = LiveReadingRepository(session) if request.app.state.live_telemetry else None
    return ReminderService(ReminderRepository(session), ServiceRecordRepository(session), live)


def get_expense_service(session: SessionDep) -> ExpenseService:
    return ExpenseService(ExpenseRepository(session))


def get_charge_session_service(request: Request, session: SessionDep) -> ChargeSessionService:
    # With live readings off there is no odometer anchor. The import reads stored readings only.
    live = LiveReadingRepository(session) if request.app.state.live_telemetry else None
    return ChargeSessionService(
        ChargeSessionRepository(session), ChargingRateRepository(session), live
    )


def get_charging_rate_service(session: SessionDep) -> ChargingRateService:
    return ChargingRateService(ChargingRateRepository(session))


def get_tyre_event_service(request: Request, session: SessionDep) -> TyreEventService:
    live = LiveReadingRepository(session) if request.app.state.live_telemetry else None
    return TyreEventService(TyreEventRepository(session), ServiceRecordRepository(session), live)


def get_warranty_coverage_service(session: SessionDep) -> WarrantyCoverageService:
    return WarrantyCoverageService(
        WarrantyCoverageRepository(session), ServiceRecordRepository(session)
    )


def get_warranty_claim_service(session: SessionDep) -> WarrantyClaimService:
    return WarrantyClaimService(WarrantyClaimRepository(session))


def get_advisory_service(request: Request, session: SessionDep) -> AdvisoryService:
    return AdvisoryService(
        AdvisoryRepository(session),
        ServiceRecordRepository(session),
        request.app.state.settings,
        request.app.state.reasoning_model,
    )


def get_live_vehicle_service(request: Request, session: SessionDep) -> LiveVehicleService:
    return LiveVehicleService(
        LiveReadingRepository(session),
        request.app.state.live_telemetry,
        request.app.state.settings,
        request.app.state.live_lock,
    )


def get_sentry_command_service(request: Request, session: SessionDep) -> SentryCommandService:
    state = request.app.state
    return SentryCommandService(
        CarCommandLogRepository(session),
        state.live_telemetry,
        state.live_lock,
        state.sentry_send_lock,
        state.sentry_sleep,
        float(state.settings.sentry_confirm_wait_seconds),
        state.sentry_hub,
    )


def get_geofence_settings_service(request: Request, session: SessionDep) -> GeofenceSettingsService:
    return GeofenceSettingsService(GeofenceSettingsRepository(session), request.app.state.settings)


def get_geofence_map_service(request: Request, session: SessionDep) -> GeofenceMapService:
    state = request.app.state
    return GeofenceMapService(
        GeofenceSettingsRepository(session), state.settings, state.live_telemetry
    )


def get_push_service(request: Request, session: SessionDep) -> PushService:
    state = request.app.state
    return PushService(PushSubscriptionRepository(session), state.settings, state.push_sender)


def get_notification_rule_service(request: Request, session: SessionDep) -> NotificationRuleService:
    return NotificationRuleService(NotificationRuleRepository(session), request.app.state.settings)


def get_auto_sentry_settings_service(
    request: Request, session: SessionDep
) -> AutoSentrySettingsService:
    return AutoSentrySettingsService(
        AutoSentrySettingsRepository(session), request.app.state.settings
    )


VehicleServiceDep = Annotated[VehicleService, Depends(get_vehicle_service)]
ServiceRecordServiceDep = Annotated[ServiceRecordService, Depends(get_service_record_service)]
ReminderServiceDep = Annotated[ReminderService, Depends(get_reminder_service)]
ExpenseServiceDep = Annotated[ExpenseService, Depends(get_expense_service)]
ChargeSessionServiceDep = Annotated[ChargeSessionService, Depends(get_charge_session_service)]
ChargingRateServiceDep = Annotated[ChargingRateService, Depends(get_charging_rate_service)]
TyreEventServiceDep = Annotated[TyreEventService, Depends(get_tyre_event_service)]
WarrantyCoverageServiceDep = Annotated[
    WarrantyCoverageService, Depends(get_warranty_coverage_service)
]
WarrantyClaimServiceDep = Annotated[WarrantyClaimService, Depends(get_warranty_claim_service)]
AdvisoryServiceDep = Annotated[AdvisoryService, Depends(get_advisory_service)]
LiveVehicleServiceDep = Annotated[LiveVehicleService, Depends(get_live_vehicle_service)]
SentryCommandServiceDep = Annotated[SentryCommandService, Depends(get_sentry_command_service)]
GeofenceSettingsServiceDep = Annotated[
    GeofenceSettingsService, Depends(get_geofence_settings_service)
]
GeofenceMapServiceDep = Annotated[GeofenceMapService, Depends(get_geofence_map_service)]
PushServiceDep = Annotated[PushService, Depends(get_push_service)]
NotificationRuleServiceDep = Annotated[
    NotificationRuleService, Depends(get_notification_rule_service)
]
AutoSentrySettingsServiceDep = Annotated[
    AutoSentrySettingsService, Depends(get_auto_sentry_settings_service)
]
