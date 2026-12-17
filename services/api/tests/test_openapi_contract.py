"""The exported OpenAPI schema (source of packages/shared-types) documents the contract's errors."""

from __future__ import annotations

from typing import Any

import pytest

from app.cli.export_openapi import build_schema


@pytest.fixture(scope="module")
def schema() -> dict[str, Any]:
    return build_schema()


def test_no_422_and_no_fastapi_validation_models(schema: dict[str, Any]) -> None:
    for item in schema["paths"].values():
        for op in item.values():
            assert "422" not in op["responses"]
    assert "HTTPValidationError" not in schema["components"]["schemas"]


def test_login_documents_401_429_with_retry_after(schema: dict[str, Any]) -> None:
    responses = schema["paths"]["/api/v1/auth/token"]["post"]["responses"]
    assert {"200", "400", "401", "429", "500"} <= set(responses)
    header = responses["429"]["headers"]["Retry-After"]
    assert header["required"] is True
    assert header["schema"]["type"] == "integer"
    ref = responses["429"]["content"]["application/json"]["schema"]["$ref"]
    assert ref.endswith("/ErrorResponse")


def test_error_code_enum_matches_contract(schema: dict[str, Any]) -> None:
    codes = schema["components"]["schemas"]["ErrorBody"]["properties"]["code"]["enum"]
    assert set(codes) == {
        "validation_error",
        "unauthenticated",
        "not_found",
        "method_not_allowed",
        "conflict",
        "rate_limited",
        "internal_error",
    }


def test_only_health_and_login_are_unauthenticated(schema: dict[str, Any]) -> None:
    open_ops = {
        (method, path)
        for path, item in schema["paths"].items()
        for method, op in item.items()
        if "security" not in op
    }
    assert open_ops == {("get", "/health"), ("post", "/api/v1/auth/token")}


REMINDER_ROUTES = {
    ("post", "/api/v1/reminders"),
    ("get", "/api/v1/reminders"),
    ("get", "/api/v1/reminders/{reminder_id}"),
    ("patch", "/api/v1/reminders/{reminder_id}"),
    ("delete", "/api/v1/reminders/{reminder_id}"),
    ("post", "/api/v1/reminders/{reminder_id}/complete-service"),
    ("get", "/api/v1/reminder-templates"),
}


def test_reminder_routes_exist_need_auth_and_document_errors(schema: dict[str, Any]) -> None:
    found = {
        (method, path)
        for path, item in schema["paths"].items()
        for method in item
        if "reminder" in path
    }
    assert found == REMINDER_ROUTES
    for method, path in REMINDER_ROUTES:
        op = schema["paths"][path][method]
        assert op["security"] == [{"bearerAuth": []}]
        assert "401" in op["responses"]
        assert "422" not in op["responses"]
    assert "200" in schema["paths"]["/api/v1/reminders"]["post"]["responses"]
    assert "201" in schema["paths"]["/api/v1/reminders"]["post"]["responses"]
    assert "409" in schema["paths"]["/api/v1/reminders"]["post"]["responses"]
    assert "204" in schema["paths"]["/api/v1/reminders/{reminder_id}"]["delete"]["responses"]


def test_reminder_input_models_forbid_extra_fields(schema: dict[str, Any]) -> None:
    for name in ("ReminderCreate", "ReminderPatch"):
        assert schema["components"]["schemas"][name]["additionalProperties"] is False
    props = schema["components"]["schemas"]["ReminderCreate"]["properties"]
    assert "status" not in props
    assert "completed_on" not in props


EXPENSE_ROUTES = {
    ("post", "/api/v1/expenses"),
    ("get", "/api/v1/expenses"),
    ("get", "/api/v1/expenses/summary"),
    ("get", "/api/v1/expenses/{expense_id}"),
    ("patch", "/api/v1/expenses/{expense_id}"),
    ("delete", "/api/v1/expenses/{expense_id}"),
}


def test_expense_routes_exist_need_auth_and_document_errors(schema: dict[str, Any]) -> None:
    found = {
        (method, path)
        for path, item in schema["paths"].items()
        for method in item
        if "expenses" in path
    }
    assert found == EXPENSE_ROUTES
    for method, path in EXPENSE_ROUTES:
        op = schema["paths"][path][method]
        assert op["security"] == [{"bearerAuth": []}]
        assert "401" in op["responses"]
        assert "422" not in op["responses"]
    post = schema["paths"]["/api/v1/expenses"]["post"]["responses"]
    assert {"200", "201", "400", "409"} <= set(post)
    assert "204" in schema["paths"]["/api/v1/expenses/{expense_id}"]["delete"]["responses"]
    params = {p["name"] for p in schema["paths"]["/api/v1/expenses"]["get"]["parameters"]}
    assert params == {"limit", "cursor", "category", "from", "to"}
    sparams = {p["name"] for p in schema["paths"]["/api/v1/expenses/summary"]["get"]["parameters"]}
    assert sparams == {"category", "from", "to"}


def test_expense_input_models_forbid_extra_fields(schema: dict[str, Any]) -> None:
    for name in ("ExpenseCreate", "ExpensePatch"):
        assert schema["components"]["schemas"][name]["additionalProperties"] is False
    assert "created_at" not in schema["components"]["schemas"]["ExpenseCreate"]["properties"]


TYRE_ROUTES = {
    ("post", "/api/v1/tyre-events"),
    ("get", "/api/v1/tyre-events"),
    ("get", "/api/v1/tyre-events/{event_id}"),
    ("patch", "/api/v1/tyre-events/{event_id}"),
    ("delete", "/api/v1/tyre-events/{event_id}"),
}


def test_tyre_routes_exist_need_auth_and_document_errors(schema: dict[str, Any]) -> None:
    found = {
        (method, path)
        for path, item in schema["paths"].items()
        for method in item
        if "tyre-events" in path
    }
    assert found == TYRE_ROUTES
    for method, path in TYRE_ROUTES:
        op = schema["paths"][path][method]
        assert op["security"] == [{"bearerAuth": []}]
        assert {"400", "401"} <= set(op["responses"])
        assert "422" not in op["responses"]
    post = schema["paths"]["/api/v1/tyre-events"]["post"]["responses"]
    assert {"200", "201", "400", "409"} <= set(post)
    assert "204" in schema["paths"]["/api/v1/tyre-events/{event_id}"]["delete"]["responses"]
    params = {p["name"] for p in schema["paths"]["/api/v1/tyre-events"]["get"]["parameters"]}
    assert params == {"limit", "cursor"}


def test_tyre_models_forbid_extra_fields_and_list_the_enums(schema: dict[str, Any]) -> None:
    schemas = schema["components"]["schemas"]
    for name in ("TyreEventCreate", "TyreEventPatch"):
        assert schemas[name]["additionalProperties"] is False
    assert "created_at" not in schemas["TyreEventCreate"]["properties"]
    assert set(schemas["TyreEventOut"]["properties"]["kind"]["enum"]) == {
        "replace",
        "rotate",
        "repair",
        "alignment",
        "balancing",
    }
    assert set(schemas["TyreEventOut"]["properties"]["wheels"]["items"]["enum"]) == {
        "driver_front",
        "passenger_front",
        "driver_rear",
        "passenger_rear",
    }
    assert "current_odometer" in schemas["TyreEventPage"]["properties"]


WARRANTY_ROUTES = {
    ("post", "/api/v1/warranty-coverages"),
    ("get", "/api/v1/warranty-coverages"),
    ("get", "/api/v1/warranty-coverages/{coverage_id}"),
    ("patch", "/api/v1/warranty-coverages/{coverage_id}"),
    ("delete", "/api/v1/warranty-coverages/{coverage_id}"),
    ("post", "/api/v1/warranty-claims"),
    ("get", "/api/v1/warranty-claims"),
    ("get", "/api/v1/warranty-claims/{claim_id}"),
    ("patch", "/api/v1/warranty-claims/{claim_id}"),
    ("delete", "/api/v1/warranty-claims/{claim_id}"),
    ("get", "/api/v1/warranty-templates"),
}


def test_warranty_routes_exist_need_auth_and_document_errors(schema: dict[str, Any]) -> None:
    found = {
        (method, path)
        for path, item in schema["paths"].items()
        for method in item
        if "warranty" in path
    }
    assert found == WARRANTY_ROUTES
    for method, path in WARRANTY_ROUTES:
        op = schema["paths"][path][method]
        assert op["security"] == [{"bearerAuth": []}]
        assert "401" in op["responses"]
        assert "422" not in op["responses"]
    for path in ("/api/v1/warranty-coverages", "/api/v1/warranty-claims"):
        assert {"200", "201", "400", "409"} <= set(schema["paths"][path]["post"]["responses"])


def test_warranty_input_models_forbid_extra_fields(schema: dict[str, Any]) -> None:
    for name in (
        "WarrantyCoverageCreate",
        "WarrantyCoveragePatch",
        "WarrantyClaimCreate",
        "WarrantyClaimPatch",
    ):
        assert schema["components"]["schemas"][name]["additionalProperties"] is False
    props = schema["components"]["schemas"]["WarrantyCoverageCreate"]["properties"]
    assert not {"status", "expired_by", "expiring_soon_by", "claim_count"} & set(props)
    assert "coverage_id" not in schema["components"]["schemas"]["WarrantyClaimPatch"]["properties"]
    assert (
        "template_ref" not in schema["components"]["schemas"]["WarrantyCoveragePatch"]["properties"]
    )


CHARGE_SESSION_ROUTES = {
    ("post", "/api/v1/charge-sessions/import"),
    ("get", "/api/v1/charge-sessions"),
    ("get", "/api/v1/charge-sessions/summary"),
    ("delete", "/api/v1/charge-sessions/{session_id}"),
    ("delete", "/api/v1/charge-sessions"),
}
CHARGING_RATE_ROUTES = {
    ("get", "/api/v1/charging-rates"),
    ("post", "/api/v1/charging-rates"),
    ("delete", "/api/v1/charging-rates/{rate_id}"),
}


def test_charge_session_routes_exist_need_auth_and_document_errors(schema: dict[str, Any]) -> None:
    found = {
        (method, path)
        for path, item in schema["paths"].items()
        for method in item
        if "charge-sessions" in path
    }
    assert found == CHARGE_SESSION_ROUTES  # no create, no edit, no single read
    for method, path in CHARGE_SESSION_ROUTES:
        op = schema["paths"][path][method]
        assert op["security"] == [{"bearerAuth": []}]
        assert {"400", "401", "500"} <= set(op["responses"])
        assert "422" not in op["responses"]
    paths = schema["paths"]
    assert "200" in paths["/api/v1/charge-sessions/import"]["post"]["responses"]
    assert "204" in paths["/api/v1/charge-sessions/{session_id}"]["delete"]["responses"]
    assert "404" in paths["/api/v1/charge-sessions/{session_id}"]["delete"]["responses"]
    assert "200" in paths["/api/v1/charge-sessions"]["delete"]["responses"]
    list_params = {p["name"] for p in paths["/api/v1/charge-sessions"]["get"]["parameters"]}
    assert list_params == {"limit", "cursor", "month"}
    summary_params = {
        p["name"] for p in paths["/api/v1/charge-sessions/summary"]["get"]["parameters"]
    }
    assert summary_params == {"from_month", "to_month"}
    confirm = paths["/api/v1/charge-sessions"]["delete"]["parameters"][0]
    assert (confirm["name"], confirm["required"], confirm["schema"]["const"]) == (
        "confirm",
        True,
        "delete_all",
    )


def test_charging_rate_routes_exist_need_auth_and_document_errors(schema: dict[str, Any]) -> None:
    found = {
        (method, path)
        for path, item in schema["paths"].items()
        for method in item
        if "charging-rates" in path
    }
    assert found == CHARGING_RATE_ROUTES
    for method, path in CHARGING_RATE_ROUTES:
        op = schema["paths"][path][method]
        assert op["security"] == [{"bearerAuth": []}]
        assert {"401", "500"} <= set(op["responses"])
        assert "422" not in op["responses"]
    post = schema["paths"]["/api/v1/charging-rates"]["post"]["responses"]
    assert {"200", "201", "400", "409"} <= set(post)
    delete = schema["paths"]["/api/v1/charging-rates/{rate_id}"]["delete"]["responses"]
    assert {"204", "404"} <= set(delete)


def test_charge_session_input_models_forbid_extra_fields(schema: dict[str, Any]) -> None:
    schemas = schema["components"]["schemas"]
    for name in ("ChargeSessionImport", "ChargeSessionImportRow", "ChargingRateCreate"):
        assert schemas[name]["additionalProperties"] is False
    assert set(schemas["ChargeSessionImportRow"]["properties"]) == {
        "started_at",
        "ended_at",
        "energy_wh",
    }
    assert "created_at" not in schemas["ChargingRateCreate"]["properties"]
    assert set(schemas["ChargeSessionPage"]["properties"]) == {"items", "next_cursor"}
    assert set(schemas["ChargeSessionEfficiency"]["properties"]["status"]["enum"]) == {
        "ok",
        "not_enough_odometer_data",
    }
