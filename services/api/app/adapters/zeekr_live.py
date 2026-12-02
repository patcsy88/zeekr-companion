"""Live Zeekr telemetry, read-only (ADR-009). Off unless the app builds it; nothing does yet.

Three parts, kept apart:
- `map_status` keeps a short allow-list of fields from one status reply and drops the rest
  (position, locks, doors, VIN, plate, nickname and everything not named here). The one lock
  field the owner approved, central locking, is read by `map_central_lock` into memory only.
- `ZeekrStatusSource` wraps the `zeekr-ev-api` client. It calls `login`, `get_vehicle_list` and
  `get_status` and `get_remote_control_state` (both reads) and nothing else, and it raises only
  fixed messages, never the server's text.
- `ZeekrLiveTelemetryProvider` serves `read_*` readings from one cached snapshot, spaces calls out,
  backs off after a failure and stops after repeated failures.

Field meanings and units were compared with the car on one reading (ADR-009). Empty strings and
unparseable values become "no reading".
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

from pydantic import SecretStr

from app.adapters.telemetry import Reading, TyrePressures
from app.adapters.zeekr_error import describe
from app.clock import today_kl
from app.config import ZEEKR_LIVE_FIELDS, Settings
from app.live_limits import (
    BATTERY_12V_VOLTS,
    BATTERY_PERCENT,
    ODOMETER_KM,
    RANGE_KM,
    SERVICE_DAYS,
    SERVICE_DISTANCE_KM,
    TYRE_CELSIUS,
    TYRE_KPA,
)

SOURCE = "zeekr_live"
log = logging.getLogger("app.zeekr_live")

_AVS = "additionalVehicleStatus"
_MAINT = (_AVS, "maintenanceStatus")
_ELEC = (_AVS, "electricVehicleStatus")
_CLIMATE = (_AVS, "climateStatus")


MAX_LOGINS_PER_DAY = 10

# The second read (`get_remote_control_state`) is reduced to this one key at the source, so no
# other key of that reply (event ids, gps state, modes) reaches `map_status`. The raw key name
# is `vstdModeState`; the owner confirmed it reflects Sentry (2026-11-03).
REMOTE_STATE_KEY = "_remoteControlState"
SENTRY_KEY = "vstdModeState"

# Central locking, live only (owner decision 2026-11-15, ADR-009 amendment): held in memory with
# the last successful read and never stored, logged or sent to the model. Not part of `Snapshot`,
# so it cannot reach the `live_reading` table.
CENTRAL_LOCK_PATH = (_AVS, "drivingSafetyStatus", "centralLockingStatus")


class ZeekrReadError(Exception):
    """A read failed. The message is fixed text; it never carries anything the server sent.

    `detail` is the safe description from `zeekr_error.describe` (class, library step, code), or
    empty. It is for the log line only.
    """

    def __init__(self, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


@dataclass(frozen=True)
class Snapshot:
    observed_at: dt.datetime | None
    odometer_km: int | None
    battery_percent: float | None
    range_km: int | None
    days_to_service: int | None
    distance_to_service_km: int | None
    tyres_kpa: TyrePressures | None
    is_charging: bool | None
    is_plugged_in: bool | None
    battery_12v_volts: float | None
    tyres_celsius: TyrePressures | None
    pre_climate_active: bool | None
    fragrance_active: bool | None
    overheat_protection_active: bool | None
    vtm_ts_active: bool | None
    engine_enable_running: bool | None
    sentry_active: bool | None


@dataclass(frozen=True)
class GeofenceInput:
    """What the geofence check may keep, in memory only (Piece B). Never stored, never logged,
    never sent to the API or a model. The position is hidden from `repr`."""

    latitude: float | None = field(repr=False)
    longitude: float | None = field(repr=False)
    usage_mode: str | None
    gear: str | None
    sentry_active: bool | None
    observed_at: dt.datetime | None


def _dig(status: object, path: tuple[str, ...]) -> object:
    node = status
    for part in path:
        node = node.get(part) if isinstance(node, Mapping) else None
    return node


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    number: float
    if isinstance(value, int | float):
        number = float(value)
    elif isinstance(value, str) and value.strip():
        try:
            number = float(value.strip())
        except ValueError:
            return None
    else:
        return None
    return number if math.isfinite(number) else None


def _whole(value: object, low: int = 0, high: int | None = None) -> int | None:
    number = _number(value)
    if number is None or number != int(number) or number < low:
        return None
    if high is not None and number > high:
        return None
    return int(number)


def _onoff(value: object) -> bool | None:
    """A real boolean, or the text "true" or "false" in any letter case. Anything else is None."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ("true", "false"):
            return text == "true"
    return None


def _charging(value: object) -> bool | None:
    """`electricVehicleStatus.chargerState` (owner readings, 2026-11-08): "2" while charging, "3"
    once charging stopped with the cable still in, "0" unplugged. Other codes are no reading.
    `isCharging` and `isPluggedIn` stayed false while the car was charging, so they are not used."""
    if value == "2":
        return True
    if value in ("3", "0"):
        return False
    return None


def _connection(value: object) -> bool | None:
    """Cable codes seen on the car (owner readings, 2026-11-08): "3" charging and "1" stopped with
    the cable in, "0" unplugged. Other codes are no reading."""
    if value in ("1", "3"):
        return True
    if value == "0":
        return False
    return None


def _plugged_in(connection: object, cross_check: object, charging: bool | None) -> bool | None:
    """`statusOfChargerConnection`, checked against `disChargeConnectStatus`, which matched it in
    every reading. If the two disagree, or the cable reads "no" while charging, there is no reading
    rather than a guess. With no cable reading, charging still means plugged in."""
    plugged = _connection(connection)
    check = _connection(cross_check)
    if plugged is not None and check is not None and plugged != check:
        return None
    if plugged is None:
        return True if charging is True else None
    if plugged is False and charging is True:
        return None
    return plugged


def _sentry(value: object) -> bool | None:
    """Only the two strings seen on the car: "1" is on, "0" is off. Anything else is None."""
    if value == "1":
        return True
    if value == "0":
        return False
    return None


def map_central_lock(status: object) -> bool | None:
    """True when locked. Only the two codes read on the owner's car (2026-11-15): "1" locked,
    "0" unlocked. Anything else is no reading."""
    value = _dig(status, CENTRAL_LOCK_PATH)
    if value == "1":
        return True
    if value == "0":
        return False
    return None


# `basicVehicleStatus.engineStatus` (owner approved 2026-11-21). The labels are the public Home
# Assistant integration's, so all four are `unverified` on the owner's car. Two sources disagree on
# the spelling (hyphen or underscore), so the value is normalised before it is looked up.
ENGINE_STATUS_PATH = ("basicVehicleStatus", "engineStatus")
ENGINE_STATUS_LABELS: dict[str, str] = {
    "engine-off": "Parked",
    "engine-running": "Driving",
    "ready": "Ready",
    "charging": "Charging",
}


def map_engine_status(status: object) -> str | None:
    """The normalised engine status ("engine-off", "engine-running", "ready" or "charging"), or
    None. The value is trimmed, lowercased and `_` becomes `-`. Anything else is no reading."""
    value = _dig(status, ENGINE_STATUS_PATH)
    if not isinstance(value, str):
        return None
    key = value.strip().lower().replace("_", "-")
    return key if key in ENGINE_STATUS_LABELS else None


_CODE = re.compile(r"\d{1,2}")


def _code(value: object) -> str | None:
    """A state code such as "0" or "13": a short whole number given as text. Else None."""
    if isinstance(value, str) and _CODE.fullmatch(value.strip()):
        return value.strip()
    return None


def _coordinate(value: object, limit: float) -> float | None:
    number = _number(value)
    if number is None or not -limit <= number <= limit:
        return None
    return number


def map_geofence(status: object) -> GeofenceInput:
    """The five values the geofence needs from one status reply, and nothing else. A position
    that is missing, out of range or exactly (0, 0) is "no position". The reading's age comes from
    the reply's top-level `updateTime` (owner decision, 2026-11-06), with no fallback: a reply
    without it reads as incomplete."""
    base = ("basicVehicleStatus",)
    lat = _coordinate(_dig(status, (*base, "position", "latitude")), 90.0)
    lon = _coordinate(_dig(status, (*base, "position", "longitude")), 180.0)
    if lat is None or lon is None or (lat == 0.0 and lon == 0.0):
        lat = lon = None
    return GeofenceInput(
        latitude=lat,
        longitude=lon,
        usage_mode=_code(_dig(status, (*base, "usageMode"))),
        gear=_code(_dig(status, (_AVS, "drivingBehaviourStatus", "gearAutoStatus"))),
        sentry_active=_sentry(_dig(status, (REMOTE_STATE_KEY, SENTRY_KEY))),
        observed_at=_observed_at(_dig(status, ("updateTime",))),
    )


def _volts(value: object) -> float | None:
    number = _number(value)
    if number is None or not BATTERY_12V_VOLTS[0] <= number <= BATTERY_12V_VOLTS[1]:
        return None
    return number


def _tyre_celsius(status: object) -> TyrePressures | None:
    names = ("tyreTempDriver", "tyreTempPassenger", "tyreTempDriverRear", "tyreTempPassengerRear")
    values: list[int] = []
    for name in names:
        number = _number(_dig(status, (*_MAINT, name)))
        if number is None or number != int(number):
            return None
        if not TYRE_CELSIUS[0] <= number <= TYRE_CELSIUS[1]:
            return None
        values.append(int(number))
    return TyrePressures(*values)  # the same four-wheel shape; the unit is degrees Celsius here


def _observed_at(value: object) -> dt.datetime | None:
    millis = _whole(value, low=1)
    if millis is None:
        return None
    try:
        return dt.datetime.fromtimestamp(millis / 1000, tz=dt.UTC)
    except (OverflowError, OSError, ValueError):
        return None


def _tyres(status: object) -> TyrePressures | None:
    names = (
        "tyreStatusDriver",
        "tyreStatusPassenger",
        "tyreStatusDriverRear",
        "tyreStatusPassengerRear",
    )
    values = [_whole(_dig(status, (*_MAINT, name)), *TYRE_KPA) for name in names]
    if any(v is None for v in values):
        return None
    driver, passenger, driver_rear, passenger_rear = (int(v) for v in values if v is not None)
    return TyrePressures(driver, passenger, driver_rear, passenger_rear)


def map_status(status: object) -> Snapshot:
    """Keep only the allow-listed fields. A range of 0 is read as 'not reported'. Values outside
    `app.live_limits` become 'no reading'."""
    percent = _number(_dig(status, (*_ELEC, "chargeLevel")))
    if percent is not None and not BATTERY_PERCENT[0] <= percent <= BATTERY_PERCENT[1]:
        percent = None
    range_km = _whole(_dig(status, (*_ELEC, "distanceToEmptyOnBatteryOnly")), *RANGE_KM)
    charging = _charging(_dig(status, (*_ELEC, "chargerState")))
    return Snapshot(
        observed_at=_observed_at(_dig(status, (*_CLIMATE, "updateTime"))),
        odometer_km=_whole(_dig(status, (*_MAINT, "odometer")), *ODOMETER_KM),
        battery_percent=percent,
        range_km=range_km,
        days_to_service=_whole(_dig(status, (*_MAINT, "daysToService")), *SERVICE_DAYS),
        distance_to_service_km=_whole(
            _dig(status, (*_MAINT, "distanceToService")), *SERVICE_DISTANCE_KM
        ),
        tyres_kpa=_tyres(status),
        is_charging=charging,
        is_plugged_in=_plugged_in(
            _dig(status, (*_ELEC, "statusOfChargerConnection")),
            _dig(status, (*_ELEC, "disChargeConnectStatus")),
            charging,
        ),
        battery_12v_volts=_volts(_dig(status, (*_MAINT, "mainBatteryStatus", "voltage"))),
        tyres_celsius=_tyre_celsius(status),
        pre_climate_active=_onoff(_dig(status, (*_CLIMATE, "preClimateActive"))),
        fragrance_active=_onoff(_dig(status, (*_CLIMATE, "fragActive"))),
        overheat_protection_active=_onoff(_dig(status, (*_CLIMATE, "climateOverHeatProActive"))),
        vtm_ts_active=_onoff(_dig(status, (*_CLIMATE, "vtmTsActive"))),
        engine_enable_running=_onoff(_dig(status, (_AVS, "runningStatus", "engineEnableRunning"))),
        sentry_active=_sentry(_dig(status, (REMOTE_STATE_KEY, SENTRY_KEY))),
    )


@dataclass(frozen=True)
class ZeekrSettings:
    username: str
    password: str
    country_code: str
    hmac_access_key: str
    hmac_secret_key: str
    password_public_key: str
    prod_secret: str
    vin_key: str
    vin_iv: str


def build_live_provider(settings: Settings) -> ZeekrLiveTelemetryProvider | None:
    """None unless the owner switched it on. Building it makes no network call: the first login
    happens on the first `read_*`, and nothing in the app calls one yet."""
    if not settings.zeekr_live_enabled:
        return None

    def secret(name: str) -> str:
        value = getattr(settings, name)
        return value.get_secret_value() if isinstance(value, SecretStr) else str(value)

    values = {name.removeprefix("zeekr_"): secret(name) for name in ZEEKR_LIVE_FIELDS}
    # Looked up at call time (not bound as a default) so a test can replace the library.
    source = ZeekrStatusSource(ZeekrSettings(**values), lambda s: _build_client(s))
    return ZeekrLiveTelemetryProvider(
        source, min_interval_s=settings.zeekr_live_interval_minutes * 60.0
    )


def _silent_logger() -> logging.Logger:
    logger = logging.getLogger("app.zeekr_live.library")
    logger.handlers = [logging.NullHandler()]
    logger.propagate = False
    logger.setLevel(logging.CRITICAL + 1)
    # The library's own module loggers write request headers at DEBUG, and its HTTP stack can log
    # URLs; keep all of them off whatever the root level is.
    for name in ("zeekr_ev_api", "urllib3", "requests"):
        quiet = logging.getLogger(name)
        quiet.setLevel(logging.CRITICAL + 1)
        quiet.propagate = False
    return logger


def _build_client(settings: ZeekrSettings) -> Any:
    from zeekr_ev_api.client import ZeekrClient  # type: ignore[import-untyped]

    return ZeekrClient(
        username=settings.username,
        password=settings.password,
        country_code=settings.country_code,
        hmac_access_key=settings.hmac_access_key,
        hmac_secret_key=settings.hmac_secret_key,
        password_public_key=settings.password_public_key,
        prod_secret=settings.prod_secret,
        vin_key=settings.vin_key,
        vin_iv=settings.vin_iv,
        logger=_silent_logger(),
        max_retries=0,
    )


class ZeekrStatusSource:
    """Returns one raw status reply. The only library calls are the four read-only ones."""

    def __init__(
        self,
        settings: ZeekrSettings,
        client_factory: Callable[[ZeekrSettings], Any] = _build_client,
    ) -> None:
        self._settings = settings
        self._factory = client_factory
        self._client: Any = None
        self._login_day: dt.date | None = None
        self._logins = 0

    def _allow_login(self) -> bool:
        today = today_kl()
        if self._login_day != today:
            self._login_day, self._logins = today, 0
        if self._logins >= MAX_LOGINS_PER_DAY:
            return False
        self._logins += 1
        return True

    def _vehicles(self) -> Any:
        if self._client is None:
            if not self._allow_login():
                raise ZeekrReadError("Zeekr login limit for today reached")
            client = self._factory(self._settings)
            client.login()
            self._client = client
        vehicles = self._client.get_vehicle_list()
        if not vehicles:
            raise ZeekrReadError("Zeekr returned no vehicle")
        return vehicles

    def vehicle(self) -> Any:
        """The logged-in vehicle, for the one command (ADR-010). Same login cap and session."""
        try:
            return self._vehicles()[0]
        except ZeekrReadError:
            self._client = None
            raise
        except Exception as exc:
            self._client = None
            raise ZeekrReadError("Zeekr read failed", describe(exc)) from None

    def __call__(self) -> Mapping[str, Any]:
        try:
            vehicles = self._vehicles()
            status = vehicles[0].get_status()
        except ZeekrReadError:
            self._client = None
            raise
        except Exception as exc:
            self._client = None
            raise ZeekrReadError("Zeekr read failed", describe(exc)) from None
        if not isinstance(status, Mapping):
            raise ZeekrReadError("Zeekr status was not an object")
        return {**status, REMOTE_STATE_KEY: self._sentry_state(vehicles)}

    def _sentry_state(self, vehicles: Any) -> dict[str, Any]:
        """One extra read. If it fails the main reading still stands and Sentry is 'no reading';
        the failure is not counted against the provider and nothing from it is logged."""
        try:
            state = vehicles[0].get_remote_control_state()
        except Exception:
            return {}
        if not isinstance(state, Mapping):
            return {}
        return {SENTRY_KEY: state.get(SENTRY_KEY)}


class ZeekrLiveTelemetryProvider:
    """Read-only. One snapshot serves every `read_*`; calls are spaced and failures back off."""

    def __init__(
        self,
        source: Callable[[], Mapping[str, Any]],
        *,
        min_interval_s: float = 300.0,
        max_backoff_s: float = 3600.0,
        max_failures: int = 5,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._source = source
        self._min_interval = min_interval_s
        self._max_backoff = max_backoff_s
        self._max_failures = max_failures
        self._clock = clock
        self._snapshot: Snapshot | None = None
        self._geofence: GeofenceInput | None = None
        self._central_locked: bool | None = None
        self._engine_status: str | None = None
        self._next_try = 0.0
        self._failures = 0
        self._fetches = 0

    @property
    def stopped(self) -> bool:
        return self._failures >= self._max_failures

    @property
    def failures(self) -> int:
        """Consecutive failed reads; 0 after a success."""
        return self._failures

    @property
    def fetches(self) -> int:
        """Real reads attempted, so a caller can tell a fresh read from a cached one."""
        return self._fetches

    @property
    def source(self) -> Callable[[], Mapping[str, Any]]:
        """The status source, so the one command can reuse its login (ADR-010)."""
        return self._source

    @property
    def snapshot(self) -> Snapshot | None:
        """The last successful snapshot, or None after a failure or before the first read."""
        return self._snapshot

    @property
    def geofence_input(self) -> GeofenceInput | None:
        """The geofence values from the last successful read, held in memory only. None before
        the first read and after a failed one."""
        return self._geofence

    @property
    def central_locked(self) -> bool | None:
        """Central locking from the last successful read, in memory only. None before the first
        read, after a failed one, and when the car gave no known code."""
        return self._central_locked

    @property
    def engine_status(self) -> str | None:
        """The normalised engine status from the last successful read, in memory only (ADR-015).
        None before the first read, after a failed one, and when the car gave no known value."""
        return self._engine_status

    def _current(self) -> Snapshot | None:
        if self.stopped or self._clock() < self._next_try:
            return self._snapshot
        self._fetches += 1
        try:
            raw = self._source()
            self._snapshot = map_status(raw)
            self._geofence = map_geofence(raw)
            self._central_locked = map_central_lock(raw)
            self._engine_status = map_engine_status(raw)
        except Exception as exc:
            self._failures += 1
            self._geofence = None
            self._central_locked = None
            self._engine_status = None
            # Never sooner than the interval, whatever the cap.
            wait = max(
                self._min_interval, min(self._min_interval * 2**self._failures, self._max_backoff)
            )
            self._next_try = self._clock() + wait
            self._snapshot = None
            detail = exc.detail if isinstance(exc, ZeekrReadError) else ""
            log.warning(
                "Zeekr read failed (%d of %d)%s",
                self._failures,
                self._max_failures,
                f": {detail}" if detail else "",
            )
            if self._failures >= self._max_failures:
                log.warning("Zeekr reads stopped until the app restarts")
        else:
            self._failures = 0
            self._next_try = self._clock() + self._min_interval
        return self._snapshot

    def _reading[T](self, pick: Callable[[Snapshot], T | None]) -> Reading[T]:
        snap = self._current()
        value = pick(snap) if snap is not None else None
        observed = snap.observed_at if snap is not None and value is not None else None
        return Reading(value=value, source=SOURCE, observed_at=observed)

    def read_odometer(self) -> Reading[int]:
        return self._reading(lambda s: s.odometer_km)

    def read_battery_percent(self) -> Reading[float]:
        return self._reading(lambda s: s.battery_percent)

    def read_range_km(self) -> Reading[int]:
        return self._reading(lambda s: s.range_km)

    def read_days_to_service(self) -> Reading[int]:
        return self._reading(lambda s: s.days_to_service)

    def read_distance_to_service_km(self) -> Reading[int]:
        return self._reading(lambda s: s.distance_to_service_km)

    def read_tyre_pressures_kpa(self) -> Reading[TyrePressures]:
        return self._reading(lambda s: s.tyres_kpa)

    def read_is_charging(self) -> Reading[bool]:
        return self._reading(lambda s: s.is_charging)

    def read_is_plugged_in(self) -> Reading[bool]:
        return self._reading(lambda s: s.is_plugged_in)
