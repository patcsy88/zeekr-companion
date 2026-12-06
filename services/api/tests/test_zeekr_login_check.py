"""The Zeekr login check: no network, no database. The client is a fake with canary values."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from app.adapters import zeekr_error
from app.cli import zeekr_login_check as check

CANARY = "CANARY-VALUE-9f3a"
ENV = {name: f"{CANARY}-{name}" for name in check.REQUIRED}
ENV[check.CONFIRM_VARIABLE] = check.CONFIRM_VALUE


class FakeVehicle:
    vin = f"{CANARY}-vin"

    def __init__(self, status_error: bool = False) -> None:
        self.data = {"vin": self.vin, "model": CANARY, "tags": [{"id": 1}], "n": 3, "flag": True}
        self.status_error = status_error
        self.status_calls = 0

    def get_status(self) -> dict[str, Any]:
        self.status_calls += 1
        if self.status_error:
            raise RuntimeError(f"token {CANARY}")
        return {"soc": 71.5, "tyres": {"fl": 2.4}, "note": CANARY}

    def get_remote_control_state(self) -> dict[str, Any]:
        self.state_calls = getattr(self, "state_calls", 0) + 1
        return {"flagA": True, "latitude": CANARY, "doorLockStatusDriver": "1", "n": 3}


class FakeClient:
    def __init__(
        self, login_error: bool = False, vehicles: list[FakeVehicle] | None = None, **kw: Any
    ) -> None:
        self.kwargs = kw
        self.login_error = login_error
        self.login_calls = 0
        self.vehicles = [FakeVehicle()] if vehicles is None else vehicles

    def login(self) -> None:
        self.login_calls += 1
        if self.login_error:
            raise RuntimeError(f"Login failed: {{'token': '{CANARY}'}}")

    def get_vehicle_list(self) -> list[FakeVehicle]:
        return self.vehicles


def run(
    capsys: pytest.CaptureFixture[str],
    args: list[str] | None = None,
    env: dict[str, str] | None = None,
    **client_options: Any,
) -> tuple[int, str, str, list[FakeClient]]:
    made: list[FakeClient] = []

    def factory(**kw: Any) -> FakeClient:
        client = FakeClient(**client_options, **kw)
        made.append(client)
        return client

    code = check.main(args or [], ENV if env is None else env, factory)
    out = capsys.readouterr()
    return code, out.out, out.err, made


def test_without_confirmation_nothing_is_built(capsys: pytest.CaptureFixture[str]) -> None:
    env = {k: v for k, v in ENV.items() if k != check.CONFIRM_VARIABLE}
    code, out, err, made = run(capsys, env=env)
    assert code == 2 and made == []
    assert "Nothing was sent" in err
    assert CANARY not in out + err


def test_missing_setting_names_it_and_builds_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    env = {k: v for k, v in ENV.items() if k != "ZEEKR_VIN_IV"}
    code, _, err, made = run(capsys, env=env)
    assert code == 2 and made == []
    assert "ZEEKR_VIN_IV" in err
    assert CANARY not in err


def test_one_login_no_retry_silent_logger(capsys: pytest.CaptureFixture[str]) -> None:
    code, _, _, made = run(capsys)
    assert code == 0
    assert len(made) == 1 and made[0].login_calls == 1
    assert made[0].kwargs["max_retries"] == 0
    assert made[0].kwargs["logger"].propagate is False


def test_output_has_field_names_and_types_but_no_values(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, err, _ = run(capsys)
    assert code == 0
    assert "$.model: str" in out and "$.tags: list of 1" in out and "$.n: int" in out
    assert "$.flag: bool" in out
    assert CANARY not in out + err
    assert "71.5" not in out


def test_status_is_read_once_only_when_asked(capsys: pytest.CaptureFixture[str]) -> None:
    vehicle = FakeVehicle()
    code, out, _, _ = run(capsys, vehicles=[vehicle])
    assert code == 0 and vehicle.status_calls == 0
    vehicle = FakeVehicle()
    code, out, err, _ = run(capsys, args=["--status"], vehicles=[vehicle])
    assert code == 0 and vehicle.status_calls == 1
    assert "$.soc: float" in out and "$.tyres.fl: float" in out
    assert CANARY not in out + err and "71.5" not in out


def test_failed_login_prints_only_the_class(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err, made = run(capsys, login_error=True)
    assert code == 1 and made[0].login_calls == 1
    assert "RuntimeError" in err
    assert CANARY not in out + err


def _bearer_login_stand_in() -> None:
    raise RuntimeError(f"Bearer login failed: {{'token': '{CANARY}'}}")


def test_failing_stage_names_the_library_function_and_no_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(zeekr_error, "LIBRARY_PACKAGE", __name__)
    try:
        _bearer_login_stand_in()
    except RuntimeError as exc:
        stage = check.failing_stage(exc)
    assert stage.startswith("_bearer_login_stand_in (line ")
    assert CANARY not in stage


def test_a_stage_named_by_our_client_beats_the_library_frame(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(zeekr_error, "LIBRARY_PACKAGE", __name__)
    try:
        _bearer_login_stand_in()
    except RuntimeError as exc:
        setattr(exc, zeekr_error.STAGE_ATTRIBUTE, "_check_user")
        assert check.failing_stage(exc) == "_check_user"
        setattr(exc, zeekr_error.STAGE_ATTRIBUTE, f"bad stage {CANARY}")
        assert check.failing_stage(exc).startswith("_bearer_login_stand_in (line ")


def test_failing_stage_is_unknown_outside_the_library() -> None:
    try:
        _bearer_login_stand_in()
    except RuntimeError as exc:
        assert check.failing_stage(exc) == "unknown"


def test_login_failure_line_has_the_stage_and_no_text(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(zeekr_error, "LIBRARY_PACKAGE", __name__)
    code, out, err, _ = run(capsys, login_error=True)
    assert code == 1
    assert "RuntimeError in FakeClient.login (line " not in err  # co_name is the bare name
    assert "RuntimeError in login (line " in err
    assert CANARY not in out + err


def test_failed_read_prints_only_the_class(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err, _ = run(capsys, args=["--status"], vehicles=[FakeVehicle(status_error=True)])
    assert code == 1
    assert "RuntimeError in unknown." in err
    assert CANARY not in out + err


def test_empty_vehicle_list_is_reported(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _, _ = run(capsys, vehicles=[])
    assert code == 0
    assert "list is empty" in out


def test_describe_never_returns_a_value() -> None:
    lines = check.describe({"a": CANARY, "b": [CANARY], "c": {"d": 1}, "x" * 60: 1})
    assert not any(CANARY in line for line in lines)
    assert "$.<long key>: int" in lines


def test_remote_state_is_read_once_only_with_its_flag(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _, made = run(capsys, args=["--status"])
    assert code == 0 and not hasattr(made[0].vehicles[0], "state_calls")
    code, out, err, made = run(capsys, args=["--remote-state"])
    vehicle = made[0].vehicles[0]
    assert code == 0 and vehicle.state_calls == 1 and vehicle.status_calls == 0
    assert made[0].login_calls == 1
    assert "$.flagA = True" in out and "$.n = 3" in out
    assert "$.latitude = <hidden>" in out
    assert "$.doorLockStatusDriver = <hidden>" in out
    assert CANARY not in out + err


def test_the_file_names_no_write_or_session_method() -> None:
    source = Path(check.__file__).read_text()
    for banned in ("do_remote_control", "set_charge_plan", "set_travel_plan"):
        assert banned not in source
    for banned in ("export_session", "load_session"):
        assert banned not in source


TOKEN = "fake-test-token-not-real-123456"


def _hint(text: str) -> str:
    return check.failure_hint(RuntimeError(text))


def test_hint_reports_a_code_after_a_code_key_and_a_known_phrase() -> None:
    text = "Bearer login failed: {'code': '079025', 'msg': 'Signature authentication failed'}"
    hint = _hint(text)
    assert "code 079025" in hint
    assert "Signature authentication failed" in hint


def test_hint_never_copies_a_token_or_unknown_text() -> None:
    text = (
        f"Bearer login failed: {{'code': 500, 'msg': 'secret {CANARY}', "
        f"'data': {{'accessToken': '{TOKEN}', 'id': 123456}}}}"
    )
    hint = _hint(text)
    assert "code 500" in hint
    assert CANARY not in hint and TOKEN not in hint and "123456" not in hint
    assert "secret" not in hint


def test_hint_ignores_digits_inside_a_token() -> None:
    hint = _hint("Bearer login failed: {'accessToken': 'abc-code=123456-xyz'}")
    assert "123456" not in hint


def test_hint_with_nothing_recognised() -> None:
    assert _hint(f"odd {CANARY}") == "no known code or message found"


def test_hint_is_printed_only_with_the_flag(capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err, _ = run(capsys, login_error=True)
    assert code == 1 and "Server hint" not in err
    code, out, err, _ = run(capsys, args=["--show-code"], login_error=True)
    assert code == 1 and "Server hint: " in err
    assert CANARY not in out + err


class ValuesVehicle(FakeVehicle):
    def get_status(self) -> dict[str, Any]:
        self.status_calls += 1
        return {
            "additionalVehicleStatus": {
                "maintenanceStatus": {
                    "odometer": 12345,
                    "tyreStatusDriver": "1",
                    "mainBatteryStatus": {"stateOfHealth": "98.5"},
                    "serviceWarningTrigger": CANARY,
                },
                "electricVehicleStatus": {"stateOfCharge": "71", "isCharging": False},
                "drivingSafetyStatus": {
                    "centralLockingStatus": CANARY,
                    "doorLockStatusDriver": CANARY,
                },
                "climateStatus": {"interiorTemp": {"nested": CANARY}},
            },
            "basicVehicleStatus": {
                "position": {"latitude": CANARY, "longitude": CANARY},
                "distanceToEmpty": "300",
            },
            "vin": CANARY,
            "plateNo": CANARY,
        }


def test_values_prints_only_the_fixed_list(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, err, made = run(capsys, args=["--values"], vehicles=[ValuesVehicle()])
    assert code == 0
    assert "maintenanceStatus.odometer = 12345" in out
    assert "stateOfHealth = '98.5'" in out
    assert "isCharging = False" in out
    assert "distanceToEmpty = '300'" in out
    assert "exteriorTemp = (absent or null)" in out
    assert CANARY not in out + err
    assert made[0].vehicles[0].status_calls == 1


def test_values_never_prints_a_nested_value(capsys: pytest.CaptureFixture[str]) -> None:
    _, out, _, _ = run(capsys, args=["--values"], vehicles=[ValuesVehicle()])
    assert "interiorTemp = (dict, not printed)" in out


def test_value_list_has_no_position_lock_door_vin_or_plate() -> None:
    banned = ("position", "latitude", "longitude", "Lock", "door", "trunk", "vin", "plate", "nick")
    for path in check.VALUE_PATHS:
        assert not any(word.lower() in path.lower() for word in banned), path


def test_values_without_the_flag_prints_the_tree_not_values(
    capsys: pytest.CaptureFixture[str],
) -> None:
    _, out, _, _ = run(capsys, args=["--status"], vehicles=[ValuesVehicle()])
    assert "Status fields" in out and "12345" not in out


SENSITIVE_STATUS = {
    "additionalVehicleStatus": {
        "maintenanceStatus": {"odometer": "13903", "tyreStatusDriver": 240},
        "electricVehicleStatus": {"chargeLevel": "71.5", "isCharging": False},
        "climateStatus": {"interiorTemp": "24"},
    },
    "basicVehicleStatus": {
        "position": {"latitude": f"{CANARY}-lat", "longitude": f"{CANARY}-lon"},
        "doorOpenStatusDriver": f"{CANARY}-door",
        "centralLockingStatus": f"{CANARY}-lock",
        "vin": f"{CANARY}-vin",
        "plateNo": f"{CANARY}-plate",
        "ownerName": f"{CANARY}-name",
        "accessToken": f"{CANARY}-token",
        "tags": [{"deviceId": f"{CANARY}-dev", "kind": "x"}],
        "blob": "A" * 80,
    },
}


def test_dump_prints_plain_values_and_hides_sensitive_looking_paths() -> None:
    text = "\n".join(check.dump_values(SENSITIVE_STATUS))
    assert "$.additionalVehicleStatus.maintenanceStatus.odometer = '13903'" in text
    assert "$.additionalVehicleStatus.electricVehicleStatus.isCharging = False" in text
    assert CANARY not in text
    assert "$.basicVehicleStatus.position.latitude = <hidden>" in text
    assert "$.basicVehicleStatus.tags[0].deviceId = <hidden>" in text
    assert "$.basicVehicleStatus.blob = <long string, hidden>" in text


@pytest.mark.parametrize(
    "key",
    [
        "drivingSafetyStatus",
        "drivingBehaviourStatus",
        "brakeFluidLevelStatus",
        "ventilateStatus",
        "aveFuelConsumptionInLatestDrivingCycle",
        "prkgCameraActive",
        "petModeStatus",
        "vpdActive",
        "moveCarActive",
        "engineSpeed",
    ],
)
def test_harmless_words_that_contain_a_short_fragment_are_not_hidden(key: str) -> None:
    assert not check._sensitive_key(key) and not check._lock_door_key(key)
    text = "\n".join(check.dump_values({key: {"x": "1"}}))
    assert "= '1'" in text and "<hidden>" not in text


@pytest.mark.parametrize(
    "key",
    [
        "latitude",
        "lat",
        "gpsstate",
        "gpsState",
        "vin",
        "plateNo",
        "nickName",
        "ownerName",
        "accessToken",
        "keyStatus",
        "deviceId",
        "userVehId",
        "position",
        "marsCoordinates_lat",
        "carLocatorStatUploadEn_location",
        "authCode",
        "moveCarAuthActive_key",
    ],
)
def test_sensitive_words_are_still_hidden(key: str) -> None:
    assert check._sensitive_key(key), key
    assert "<hidden>" in "\n".join(check.dump_values({key: CANARY}))
    assert CANARY not in "\n".join(check.dump_values({key: CANARY}, include_lock_door=True))


@pytest.mark.parametrize(
    "key",
    [
        "doorLockStatusDriver",
        "centralLockingStatus",
        "trunkOpenStatus",
        "doorOpenStatusDriver",
        "engineHoodOpenStatus",
        "lockStatus",
        "privateLockStatus",
    ],
)
def test_lock_and_door_words_are_hidden_unless_asked(key: str) -> None:
    assert check._lock_door_key(key), key
    assert "<hidden>" in "\n".join(check.dump_values({key: CANARY}))
    assert CANARY in "\n".join(check.dump_values({key: CANARY}, include_lock_door=True))


def test_dump_hides_lock_and_door_unless_asked() -> None:
    default = "\n".join(check.dump_values(SENSITIVE_STATUS))
    assert "doorOpenStatusDriver = <hidden>" in default
    asked = "\n".join(check.dump_values(SENSITIVE_STATUS, include_lock_door=True))
    assert CANARY + "-door" in asked and CANARY + "-lock" in asked
    for never in ("-lat", "-lon", "-vin", "-plate", "-name", "-token", "-dev"):
        assert CANARY + never not in asked


def test_dump_flag_reads_status_once_and_prints_only_plain_status_values(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, err, made = run(capsys, ["--dump"])
    assert code == 0
    assert made[0].vehicles[0].status_calls == 1
    assert "All plain status values" in out
    assert "$.soc = 71.5" in out
    assert [line for line in (out + err).splitlines() if CANARY in line] == [
        "  $.note = 'CANARY-VALUE-9f3a'"
    ]


def test_dump_without_confirmation_sends_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    code, _, _, made = run(capsys, ["--dump"], env={})
    assert code == 2 and made == []


def test_only_the_position_trust_flag_is_shown_inside_the_hidden_group() -> None:
    status = {
        "basicVehicleStatus": {
            "position": {
                "latitude": CANARY,
                "longitude": CANARY,
                "posCanBeTrusted": "true",
                "altitude": 12,
                "marsCoordinates": {"latitude": CANARY},
            },
        }
    }
    out = "\n".join(check.dump_values(status))
    assert "position.posCanBeTrusted = 'true'" in out
    assert "position.latitude = <hidden>" in out
    assert "position.altitude = <hidden>" in out
    assert "marsCoordinates.latitude = <hidden>" in out
    assert CANARY not in out


def test_a_long_or_structured_trust_flag_stays_hidden() -> None:
    for bad in ("x" * 30, "a b", {"lat": CANARY}, [CANARY], None, 1.5):
        status = {"position": {"posCanBeTrusted": bad, "latitude": CANARY}}
        out = "\n".join(check.dump_values(status))
        assert "x" * 30 not in out and CANARY not in out
        assert "position.posCanBeTrusted = 'a b'" not in out


def test_show_all_prints_every_value_including_sensitive_ones() -> None:
    status = dict(SENSITIVE_STATUS)
    status["basicVehicleStatus"] = {
        **SENSITIVE_STATUS["basicVehicleStatus"],
        "tags": [{"deviceId": f"{CANARY}-dev-{i}"} for i in range(8)],
    }
    out = "\n".join(check.dump_values(status, show_all=True))
    for part in ("-lat", "-lon", "-vin", "-plate", "-name", "-token", "-door", "-lock"):
        assert CANARY + part in out
    assert "A" * 80 in out and "<hidden>" not in out and "hidden" not in out
    assert f"{CANARY}-dev-7" in out


def test_show_all_is_off_by_default_and_needs_its_flag(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code, out, err, _ = run(capsys, ["--remote-state"])
    assert code == 0 and "$.latitude = <hidden>" in out and "WARNING" not in out
    code, out, err, _ = run(capsys, ["--remote-state", "--dump", "--show-all"])
    assert code == 0 and "WARNING: --show-all" in out
    assert "$.latitude = '" + CANARY + "'" in out
    assert "$.doorLockStatusDriver = '1'" in out
    assert "$.vin = '" + CANARY + "-vin'" in out
    assert "hidden" not in out.replace("nothing hidden", "").replace("Nothing below is hidden", "")
    assert CANARY + "-VALUE" not in err
