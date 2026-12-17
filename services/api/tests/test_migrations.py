"""AC-2: migrations apply to an empty database and can be re-run."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from sqlalchemy import create_engine, inspect, text

from tests.conftest import run_migrations


def test_ac2_migrations_apply_and_rerun_cleanly(fresh_database_url: str) -> None:
    run_migrations(fresh_database_url)
    run_migrations(fresh_database_url)  # second run must be a no-op, not an error

    engine = create_engine(fresh_database_url)
    try:
        inspector = inspect(engine)
        assert {
            "vehicle",
            "service_record",
            "reminder",
            "expense",
            "warranty_coverage",
            "warranty_claim",
            "owner_account",
            "alembic_version",
        } <= set(inspector.get_table_names())
        columns = {c["name"] for c in inspector.get_columns("service_record")}
        assert {"id", "date", "odometer", "cost_minor", "currency", "created_at"} <= columns
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM alembic_version")).scalar_one() == 1
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0025"
            )
    finally:
        engine.dispose()


def test_models_match_migrations(fresh_database_url: str) -> None:
    """No drift between SQLAlchemy models and what the migrations create."""
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.models import Base

    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    try:
        with engine.connect() as conn:
            diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    finally:
        engine.dispose()
    assert diff == []


def test_ac29_reminder_migration_downgrades_and_reapplies(fresh_database_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    from tests.conftest import API_ROOT

    run_migrations(fresh_database_url)
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    import os

    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0001")
        engine = create_engine(fresh_database_url)
        assert "reminder" not in inspect(engine).get_table_names()
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    assert "reminder" in inspect(engine).get_table_names()
    engine.dispose()


def test_ac47_expense_migration_downgrades_and_reapplies(fresh_database_url: str) -> None:
    import os

    from alembic import command
    from alembic.config import Config

    from tests.conftest import API_ROOT

    run_migrations(fresh_database_url)
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0002")
        engine = create_engine(fresh_database_url)
        tables = set(inspect(engine).get_table_names())
        assert "expense" not in tables
        assert "reminder" in tables
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0002"
            )
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)
    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    insp = inspect(engine)
    assert "expense" in insp.get_table_names()
    assert "ix_expense_history" in {i["name"] for i in insp.get_indexes("expense")}
    engine.dispose()


def test_ac68_warranty_migration_downgrades_and_reapplies(fresh_database_url: str) -> None:
    import os

    from alembic import command
    from alembic.config import Config

    from tests.conftest import API_ROOT

    run_migrations(fresh_database_url)
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0003")
        engine = create_engine(fresh_database_url)
        tables = set(inspect(engine).get_table_names())
        assert not {"warranty_coverage", "warranty_claim"} & tables
        assert "expense" in tables
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0003"
            )
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)
    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    insp = inspect(engine)
    assert {"warranty_coverage", "warranty_claim"} <= set(insp.get_table_names())
    assert "ix_warranty_claim_history" in {i["name"] for i in insp.get_indexes("warranty_claim")}
    fk = insp.get_foreign_keys("warranty_claim")[0]
    assert fk["referred_table"] == "warranty_coverage"
    assert fk["options"]["ondelete"] == "CASCADE"
    engine.dispose()


def test_adr008_energy_migration_downgrades_keeps_rows_and_reapplies(
    fresh_database_url: str,
) -> None:
    import os

    from alembic import command
    from alembic.config import Config

    from tests.conftest import API_ROOT

    run_migrations(fresh_database_url)
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    engine = create_engine(fresh_database_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO expense (id, date, category, amount_minor, energy_wh) "
                "VALUES (gen_random_uuid(), DATE '2026-09-01', 'charging', 1000, 5000)"
            )
        )
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0005")
        assert "energy_wh" not in {c["name"] for c in inspect(engine).get_columns("expense")}
        with engine.connect() as conn:
            assert conn.execute(text("SELECT count(*) FROM expense")).scalar_one() == 1
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0005"
            )
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)
    columns = {c["name"] for c in inspect(engine).get_columns("expense")}
    assert "energy_wh" in columns
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM expense")).scalar_one() == 1
        assert conn.execute(text("SELECT energy_wh FROM expense")).scalar_one() is None
    engine.dispose()


def test_adr008_advisory_migration_downgrades_and_reapplies(fresh_database_url: str) -> None:
    import os

    from alembic import command
    from alembic.config import Config

    from tests.conftest import API_ROOT

    run_migrations(fresh_database_url)
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    engine = create_engine(fresh_database_url)
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0006")
        tables = set(inspect(engine).get_table_names())
        assert not {"advisory_proposal", "advisory_model_call"} & tables
        assert "expense" in tables
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)
    assert {"advisory_proposal", "advisory_model_call"} <= set(inspect(engine).get_table_names())
    engine.dispose()


def test_live_reading_migration_downgrades_and_reapplies(fresh_database_url: str) -> None:
    import os

    from alembic import command
    from alembic.config import Config

    from tests.conftest import API_ROOT

    run_migrations(fresh_database_url)
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0007")
        engine = create_engine(fresh_database_url)
        assert "live_reading" not in inspect(engine).get_table_names()
        assert "advisory_proposal" in inspect(engine).get_table_names()
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    insp = inspect(engine)
    assert "live_reading" in insp.get_table_names()
    assert "uq_live_reading_observed_at" in {
        c["name"] for c in insp.get_unique_constraints("live_reading")
    }
    engine.dispose()


def test_0009_live_additions_downgrade_and_reapply_keep_the_bounds(
    fresh_database_url: str,
) -> None:
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy.exc import IntegrityError

    from tests.conftest import API_ROOT

    run_migrations(fresh_database_url)
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0008")
        engine = create_engine(fresh_database_url)
        cols = {c["name"] for c in inspect(engine).get_columns("live_reading")}
        assert "battery_12v_volts" not in cols and not any("tyre_temp" in c for c in cols)
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    volt, temp = "battery_12v_volts", "tyre_temp_driver_front_c"
    for column, bad in ((volt, 5.9), (volt, 20.1), (temp, -41), (temp, 151)):
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(
                text(
                    f"INSERT INTO live_reading (id, observed_at, received_at, {column}) "  # noqa: S608
                    "VALUES (gen_random_uuid(), now(), now(), :v)"
                ),
                {"v": bad},
            )
    engine.dispose()


def test_0010_service_record_reminder_id_downgrades_and_reapplies(
    fresh_database_url: str,
) -> None:
    import os

    from alembic import command
    from alembic.config import Config

    from tests.conftest import API_ROOT

    run_migrations(fresh_database_url)
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0009")
        engine = create_engine(fresh_database_url)
        cols = {c["name"] for c in inspect(engine).get_columns("service_record")}
        assert "reminder_id" not in cols
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    cols = {c["name"] for c in inspect(engine).get_columns("service_record")}
    assert "reminder_id" in cols
    engine.dispose()


def test_0011_sentry_column_downgrades_and_reapplies(fresh_database_url: str) -> None:
    import os

    from alembic import command
    from alembic.config import Config

    from tests.conftest import API_ROOT

    run_migrations(fresh_database_url)
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0010")
        engine = create_engine(fresh_database_url)
        cols = {c["name"] for c in inspect(engine).get_columns("live_reading")}
        assert "sentry_active" not in cols and "engine_enable_running" in cols
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    columns = {c["name"]: c for c in inspect(engine).get_columns("live_reading")}
    assert "sentry_active" in columns and columns["sentry_active"]["nullable"] is True
    engine.dispose()


def test_0012_command_log_downgrades_and_reapplies(fresh_database_url: str) -> None:
    import os

    from alembic import command
    from alembic.config import Config

    from tests.conftest import API_ROOT

    run_migrations(fresh_database_url)
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0011")
        engine = create_engine(fresh_database_url)
        assert "car_command_log" not in inspect(engine).get_table_names()
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    cols = {c["name"] for c in inspect(engine).get_columns("car_command_log")}
    assert cols == {
        "id",
        "created_at",
        "desired",
        "source",
        "result",
        "state_after",
        "skip_reason",
    }
    engine.dispose()


def test_0013_geofence_allows_the_new_condition_and_status_and_downgrades(
    fresh_database_url: str,
) -> None:
    import os
    import uuid

    from alembic import command
    from alembic.config import Config
    from sqlalchemy.exc import IntegrityError

    from tests.conftest import API_ROOT

    def insert(conn: Any, condition: str, status: str, decided: bool) -> None:
        conn.execute(
            text(
                "INSERT INTO advisory_proposal (id, condition, dedupe_key, status, inputs, "
                "source_refs, explanation_status, rule_version, decided_at) VALUES "
                "(:id, :c, :k, :s, '{}', '[]', 'disabled', 1, :d)"
            ),
            {
                "id": uuid.uuid4(),
                "c": condition,
                "k": str(uuid.uuid4()),
                "s": status,
                "d": dt.datetime.now(dt.UTC) if decided else None,
            },
        )

    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    with engine.begin() as conn:
        insert(conn, "sentry_off_outside_geofence", "proposed", False)
        insert(conn, "sentry_off_outside_geofence", "closed", True)
        insert(conn, "date_vs_km_service", "dismissed", True)
    with pytest.raises(IntegrityError), engine.begin() as conn:
        insert(conn, "sentry_off_outside_geofence", "closed", False)  # closed needs decided_at
    with pytest.raises(IntegrityError), engine.begin() as conn:
        insert(conn, "something_else", "proposed", False)
    with pytest.raises(IntegrityError), engine.begin() as conn:
        insert(conn, "date_vs_km_service", "reopened", True)
    engine.dispose()

    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0012")
        engine = create_engine(fresh_database_url)
        with engine.connect() as conn:
            left = conn.execute(
                text("SELECT condition, status FROM advisory_proposal ORDER BY condition")
            ).all()
        engine.dispose()
        assert [tuple(r) for r in left] == [("date_vs_km_service", "dismissed")]
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)


def test_0014_geofence_settings_checks_and_downgrade(fresh_database_url: str) -> None:
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy.exc import IntegrityError

    from tests.conftest import API_ROOT

    def insert(conn: Any, **over: Any) -> None:
        values: dict[str, Any] = {
            "id": 1,
            "r": 5,
            "i": 5,
            "s": 30,
            "g": [0],
            "u": [0],
            "t": dt.datetime.now(dt.UTC),
        }
        values.update(over)
        conn.execute(
            text(
                "INSERT INTO geofence_settings (id, radius_km, interval_minutes, stale_minutes, "
                "gear_codes, usage_mode_codes, updated_at) VALUES (:id, :r, :i, :s, :g, :u, :t)"
            ),
            values,
        )

    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    with engine.begin() as conn:
        insert(conn)
    for bad in (
        {"id": 2},
        {"r": 0},
        {"r": 101},
        {"i": 4},
        {"s": 31},
        {"s": 0},
        {"g": []},
        {"u": [0, 1, 2, 3, 4, 13]},
    ):
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(text("DELETE FROM geofence_settings"))
            insert(conn, **bad)
    engine.dispose()

    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0013")
        engine = create_engine(fresh_database_url)
        with engine.connect() as conn:
            assert conn.execute(text("SELECT to_regclass('geofence_settings')")).scalar() is None
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)


def test_0018_office_radius_is_nullable_checked_and_downgrades(fresh_database_url: str) -> None:
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy.exc import IntegrityError

    from tests.conftest import API_ROOT

    def insert(conn: Any, office: Any) -> None:
        conn.execute(text("DELETE FROM geofence_settings"))
        conn.execute(
            text(
                "INSERT INTO geofence_settings (id, radius_km, office_radius_km, interval_minutes, "
                "stale_minutes, gear_codes, usage_mode_codes, updated_at) "
                "VALUES (1, 5, :o, 5, 30, '{0}', '{0}', now())"
            ),
            {"o": office},
        )

    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    for good in (None, 0.01, 2, 100):
        with engine.begin() as conn:
            insert(conn, good)
    for bad in (0, -1, 100.01):
        with pytest.raises(IntegrityError), engine.begin() as conn:
            insert(conn, bad)
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM geofence_settings"))
    engine.dispose()

    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0017")
        engine = create_engine(fresh_database_url)
        with engine.connect() as conn:
            columns = conn.execute(
                text(
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_name = 'geofence_settings'"
                )
            ).scalars()
            assert "office_radius_km" not in set(columns)
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)


def test_0019_push_subscription_checks_and_downgrade(fresh_database_url: str) -> None:
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy.exc import IntegrityError

    from tests.conftest import API_ROOT

    def insert(conn: Any, **over: Any) -> None:
        values: dict[str, Any] = {
            "id": uuid.uuid4(),
            "e": "https://push.example.test/a",
            "p": "k",
            "a": "s",
            "f": 0,
        }
        values.update(over)
        conn.execute(
            text(
                "INSERT INTO push_subscription (id, endpoint, p256dh, auth, created_at, "
                "failure_count) VALUES (:id, :e, :p, :a, now(), :f)"
            ),
            values,
        )

    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    with engine.begin() as conn:
        insert(conn)
        insert(conn, e="https://push.example.test/b", f=5)
    bad: list[dict[str, Any]] = [
        {"e": "https://push.example.test/a"},
        {"e": ""},
        {"e": "https://x.test/" + "a" * 2048},
        {"e": "https://x.test/c", "p": ""},
        {"e": "https://x.test/d", "a": ""},
        {"e": "https://x.test/e", "p": "k" * 257},
        {"e": "https://x.test/f", "f": 6},
        {"e": "https://x.test/g", "f": -1},
    ]
    for over in bad:
        with pytest.raises(IntegrityError), engine.begin() as conn:
            insert(conn, **over)
    engine.dispose()

    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0018")
        engine = create_engine(fresh_database_url)
        with engine.connect() as conn:
            assert conn.execute(text("SELECT to_regclass('push_subscription')")).scalar() is None
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)


def test_0020_renewal_details_checks_and_downgrade(fresh_database_url: str) -> None:
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy.exc import IntegrityError

    from tests.conftest import API_ROOT

    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    ins = (
        "INSERT INTO reminder (id, kind, title, due_date, {col}) "
        "VALUES (gen_random_uuid(), '{kind}', 't', DATE '2027-01-01', {val})"
    )
    with engine.begin() as conn:
        conn.execute(text(ins.format(col="insurer", kind="insurance_renewal", val="'Example'")))
        conn.execute(text(ins.format(col="amount_minor", kind="road_tax_renewal", val="5")))
    for col, kind, val in [
        ("insurer", "road_tax_renewal", "'x'"),
        ("insurer_phone", "service", "'1'"),
        ("amount_minor", "insurance_renewal", "5"),
        ("cover_type", "insurance_renewal", "'bad'"),
        ("premium_minor", "insurance_renewal", "-1"),
        ("amount_minor", "road_tax_renewal", "100000001"),
    ]:
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(text(ins.format(col=col, kind=kind, val=val)))
    engine.dispose()

    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0019")
        engine = create_engine(fresh_database_url)
        with engine.connect() as conn:
            columns = {
                r[0]
                for r in conn.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'reminder'"
                    )
                )
            }
        engine.dispose()
        assert columns.isdisjoint(
            {"insurer", "cover_type", "premium_minor", "insurer_phone", "amount_minor"}
        )
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)


def test_0015_auto_sentry_checks_and_downgrade(fresh_database_url: str) -> None:
    import os
    import uuid

    from alembic import command
    from alembic.config import Config
    from sqlalchemy.exc import IntegrityError

    from tests.conftest import API_ROOT

    def log_row(conn: Any, **over: Any) -> None:
        values: dict[str, Any] = {
            "id": uuid.uuid4(),
            "t": dt.datetime.now(dt.UTC),
            "d": "on",
            "s": "manual",
            "r": "sent",
            "a": "on",
            "k": None,
        }
        values.update(over)
        conn.execute(
            text(
                "INSERT INTO car_command_log (id, created_at, desired, source, result, "
                "state_after, skip_reason) VALUES (:id, :t, :d, :s, :r, :a, :k)"
            ),
            values,
        )

    def setting(conn: Any, **over: Any) -> None:
        values: dict[str, Any] = {"id": 1, "e": False, "q": 60, "t": dt.datetime.now(dt.UTC)}
        values.update(over)
        conn.execute(
            text(
                "INSERT INTO auto_sentry_settings (id, enabled, quiet_minutes, updated_at) "
                "VALUES (:id, :e, :q, :t)"
            ),
            values,
        )

    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    with engine.begin() as conn:
        log_row(conn)
        log_row(conn, s="auto", r="failed", a=None)
        log_row(conn, s="auto", r="skipped", a=None, k="quiet_period")
        setting(conn)
    for bad_log in (
        {"s": "robot"},
        {"r": "maybe"},
        {"k": "because"},
        {"r": "skipped", "s": "auto", "a": None},  # a skip needs its reason
        {"k": "busy"},  # a reason only goes with a skip
        {"r": "skipped", "s": "manual", "a": None, "k": "busy"},  # only automatic sends are skipped
    ):
        with pytest.raises(IntegrityError), engine.begin() as conn:
            log_row(conn, **bad_log)
    for bad_setting in ({"id": 2}, {"q": 4}, {"q": 1441}):
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(text("DELETE FROM auto_sentry_settings"))
            setting(conn, **bad_setting)
    engine.dispose()

    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0014")
        engine = create_engine(fresh_database_url)
        with engine.connect() as conn:
            assert conn.execute(text("SELECT to_regclass('auto_sentry_settings')")).scalar() is None
            left = conn.execute(text("SELECT source, result FROM car_command_log")).all()
        assert [tuple(r) for r in left] == [("manual", "sent")]
        assert "skip_reason" not in {
            c["name"] for c in inspect(engine).get_columns("car_command_log")
        }
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)


def test_0016_owner_mfa_checks_and_downgrade(fresh_database_url: str) -> None:
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy.exc import DataError, IntegrityError

    from tests.conftest import API_ROOT

    def insert(conn: Any, **over: Any) -> None:
        values: dict[str, Any] = {
            "id": 1,
            "s": "A" * 32,
            "l": 0,
            "r": ["scrypt:x"],
            "t": dt.datetime.now(dt.UTC),
        }
        values.update(over)
        conn.execute(
            text(
                "INSERT INTO owner_mfa (id, secret, last_step, recovery_hashes, created_at, "
                "updated_at) VALUES (:id, :s, :l, :r, :t, :t)"
            ),
            values,
        )

    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    with engine.begin() as conn:
        insert(conn)
    for bad in ({"id": 2}, {"s": "short"}, {"l": -1}, {"r": None}):
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(text("DELETE FROM owner_mfa"))
            insert(conn, **bad)
    with pytest.raises(DataError), engine.begin() as conn:
        conn.execute(text("DELETE FROM owner_mfa"))
        insert(conn, s="A" * 257)
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(text("DELETE FROM owner_mfa"))
        insert(conn)
        insert(conn)
    engine.dispose()

    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0015")
        engine = create_engine(fresh_database_url)
        with engine.connect() as conn:
            assert conn.execute(text("SELECT to_regclass('owner_mfa')")).scalar() is None
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)


def test_0024_encrypts_the_mfa_secret_and_downgrade_restores_it(
    fresh_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from alembic import command
    from alembic.config import Config

    from app import secret_box
    from tests.conftest import API_ROOT, TOKEN_SECRET

    plain = "TESTTESTTESTTESTTESTTESTTESTTEST"
    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    monkeypatch.setenv("DATABASE_URL", fresh_database_url)
    monkeypatch.setenv("TOKEN_SECRET", TOKEN_SECRET)

    def stored() -> str:
        engine = create_engine(fresh_database_url)
        try:
            with engine.connect() as conn:
                return str(conn.execute(text("SELECT secret FROM owner_mfa")).scalar_one())
        finally:
            engine.dispose()

    command.upgrade(cfg, "0023")
    engine = create_engine(fresh_database_url)
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO owner_mfa (id, secret, last_step, recovery_hashes, created_at, "
                "updated_at) VALUES (1, :s, 0, :r, now(), now())"
            ),
            {"s": plain, "r": ["scrypt:x"]},
        )
    engine.dispose()

    command.upgrade(cfg, "head")
    assert secret_box.is_encrypted(stored()) and plain not in stored()
    assert secret_box.decrypt(stored(), TOKEN_SECRET) == plain

    command.downgrade(cfg, "0023")
    assert stored() == plain


def test_0024_with_no_mfa_row_needs_no_token_secret(
    fresh_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("TOKEN_SECRET", raising=False)
    run_migrations(fresh_database_url)


def test_ac86_tyre_event_migration_constraints_downgrade_and_reapply(
    fresh_database_url: str,
) -> None:
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy.exc import IntegrityError

    from tests.conftest import API_ROOT

    def insert(conn: Any, **over: Any) -> None:
        values: dict[str, Any] = {
            "id": str(uuid.uuid4()),
            "d": dt.date(2026, 1, 1),
            "k": "replace",
            "w": ["driver_front"],
            "o": 100,
            "b": "brand",
            "c": 0,
            "cur": "MYR",
        }
        values.update(over)
        conn.execute(
            text(
                "INSERT INTO tyre_event (id, date, kind, wheels, odometer, brand, cost_minor, "
                "currency) VALUES (:id, :d, :k, CAST(:w AS varchar(20)[]), :o, :b, :c, :cur)"
            ),
            values,
        )

    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    with engine.begin() as conn:
        insert(conn)
        insert(conn, k="rotate", b=None, c=None, w=["driver_front", "passenger_rear"])
    for bad in (
        {"k": "swap"},
        {"w": []},
        {"w": ["spare"]},
        {"w": ["driver_front"] * 5},
        {"o": -1},
        {"o": 10_000_001},
        {"c": -1},
        {"c": 10**12 + 1},
        {"cur": "USD"},
        {"d": dt.date(1999, 12, 31)},
        {"k": "rotate"},  # brand set on a non-replace kind
    ):
        with pytest.raises(IntegrityError), engine.begin() as conn:
            insert(conn, **bad)
    insp = inspect(engine)
    assert "ix_tyre_event_history" in {i["name"] for i in insp.get_indexes("tyre_event")}
    engine.dispose()

    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0016")
        engine = create_engine(fresh_database_url)
        tables = set(inspect(engine).get_table_names())
        assert "tyre_event" not in tables
        assert "owner_mfa" in tables
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0016"
            )
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)
    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    assert "tyre_event" in inspect(engine).get_table_names()
    engine.dispose()


def test_0021_notification_rules_checks_and_downgrade(fresh_database_url: str) -> None:
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy.exc import IntegrityError

    from tests.conftest import API_ROOT

    def insert(conn: Any, **over: Any) -> None:
        values: dict[str, Any] = {
            "id": uuid.uuid4(),
            "n": "Rule",
            "m": "all",
            "c": '[{"field": "gear", "codes": ["0"]}]',
            "cd": 10,
            "r": None,
        }
        values.update(over)
        conn.execute(
            text(
                "INSERT INTO notification_rules (id, name, match, conditions, cooldown_minutes, "
                "last_result, created_at, updated_at) "
                "VALUES (:id, :n, :m, CAST(:c AS jsonb), :cd, :r, now(), now())"
            ),
            values,
        )

    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    with engine.begin() as conn:
        insert(conn)
        insert(conn, cd=0, r="matched, sent")
        insert(conn, cd=1440, m="any", n="x" * 60)
    bad: list[dict[str, Any]] = [
        {"n": ""},
        {"n": "x" * 61},
        {"m": "some"},
        {"c": "[]"},
        {"c": "{}"},
        {"c": '[{"a":1},{"a":1},{"a":1},{"a":1},{"a":1}]'},
        {"cd": -1},
        {"cd": 1441},
        {"r": "at the office"},
    ]
    for over in bad:
        with pytest.raises(IntegrityError), engine.begin() as conn:
            insert(conn, **over)
    engine.dispose()

    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0020")
        engine = create_engine(fresh_database_url)
        with engine.connect() as conn:
            assert conn.execute(text("SELECT to_regclass('notification_rules')")).scalar() is None
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)


def test_0022_rule_message_default_check_and_downgrade(fresh_database_url: str) -> None:
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy.exc import IntegrityError

    from tests.conftest import API_ROOT

    plain = text(
        "INSERT INTO notification_rules (id, name, match, conditions, cooldown_minutes, "
        "created_at, updated_at) VALUES (:id, 'Rule', 'all', "
        'CAST(\'[{"field": "gear", "codes": ["0"]}]\' AS jsonb), 10, now(), now())'
    )
    chosen = text(
        "INSERT INTO notification_rules (id, name, match, conditions, cooldown_minutes, "
        "created_at, updated_at, message) VALUES (:id, 'Rule', 'all', "
        'CAST(\'[{"field": "gear", "codes": ["0"]}]\' AS jsonb), 10, now(), now(), :m)'
    )

    def insert(conn: Any, m: str | None = None) -> None:
        if m is None:
            conn.execute(plain, {"id": uuid.uuid4()})
        else:
            conn.execute(chosen, {"id": uuid.uuid4(), "m": m})

    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    with engine.begin() as conn:
        insert(conn)
        insert(conn, "rule_name")
        rows = conn.execute(text("SELECT message FROM notification_rules ORDER BY message")).all()
    assert [r[0] for r in rows] == ["central_locking", "rule_name"]
    for bad in ("", "name", "Rule_name"):
        with pytest.raises(IntegrityError), engine.begin() as conn:
            insert(conn, bad)
    engine.dispose()

    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0021")
        engine = create_engine(fresh_database_url)
        with engine.connect() as conn:
            cols = {c["name"] for c in inspect(engine).get_columns("notification_rules")}
            assert "message" not in cols
            assert conn.execute(text("SELECT count(*) FROM notification_rules")).scalar_one() == 2
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)


def test_0023_rule_message_accepts_matched_values_and_downgrade_resets_it(
    fresh_database_url: str,
) -> None:
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy.exc import IntegrityError

    from tests.conftest import API_ROOT

    chosen = text(
        "INSERT INTO notification_rules (id, name, match, conditions, cooldown_minutes, "
        "created_at, updated_at, message) VALUES (:id, 'Rule', 'all', "
        'CAST(\'[{"field": "gear", "codes": ["0"]}]\' AS jsonb), 10, now(), now(), :m)'
    )
    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    with engine.begin() as conn:
        for m in ("central_locking", "rule_name", "matched_values"):
            conn.execute(chosen, {"id": uuid.uuid4(), "m": m})
    for bad in ("", "values", "Matched_values"):
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(chosen, {"id": uuid.uuid4(), "m": bad})
    engine.dispose()

    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0022")
        engine = create_engine(fresh_database_url)
        with engine.begin() as conn:
            rows = conn.execute(
                text("SELECT message FROM notification_rules ORDER BY message")
            ).all()
            assert [r[0] for r in rows] == ["central_locking", "central_locking", "rule_name"]
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(chosen, {"id": uuid.uuid4(), "m": "matched_values"})
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)


def test_0025_charge_session_and_rate_checks_unique_index_and_downgrade(
    fresh_database_url: str,
) -> None:
    import os

    from alembic import command
    from alembic.config import Config
    from sqlalchemy.exc import DataError, IntegrityError

    from tests.conftest import API_ROOT

    start = dt.datetime(2026, 12, 16, 13, 30, tzinfo=dt.UTC)

    def session_row(conn: Any, **over: Any) -> None:
        values: dict[str, Any] = {
            "id": uuid.uuid4(),
            "l": "Home",
            "s": start,
            "wh": 12345,
            "km": 15230,
        }
        values.update(over)
        values.setdefault("e", values["s"] + dt.timedelta(hours=1))
        conn.execute(
            text(
                "INSERT INTO charge_session (id, charger_label, started_at, ended_at, energy_wh, "
                "odometer_km_at_start) VALUES (:id, :l, :s, :e, :wh, :km)"
            ),
            values,
        )

    def rate_row(conn: Any, **over: Any) -> None:
        values: dict[str, Any] = {
            "id": uuid.uuid4(),
            "d": dt.date(2026, 12, 1),
            "r": 3000,
        }
        values.update(over)
        conn.execute(
            text(
                "INSERT INTO charging_rate (id, effective_from, rate_centisen_per_kwh) "
                "VALUES (:id, :d, :r)"
            ),
            values,
        )

    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    with engine.begin() as conn:
        session_row(conn)
        session_row(conn, l="Garage")  # the same start under another label is another session
        session_row(conn, s=start + dt.timedelta(days=1), e=start + dt.timedelta(days=1), km=None)
        session_row(conn, s=start + dt.timedelta(days=2), wh=1, km=0)
        session_row(conn, s=start + dt.timedelta(days=3), wh=1_000_000, km=10_000_000)
        rate_row(conn)
        rate_row(conn, d=dt.date(2000, 1, 1), r=1)
        rate_row(conn, d=dt.date(2027, 1, 1), r=100_000)
    bad_sessions: list[dict[str, Any]] = [
        {"wh": 0},
        {"wh": 1_000_001},
        {"e": start - dt.timedelta(seconds=1)},  # ends before it starts
        {"s": dt.datetime(1999, 12, 31, 23, 59, tzinfo=dt.UTC), "e": start},
        {"km": -1},
        {"km": 10_000_001},
        {"wh": None},
        {"l": None},
        {},  # the same label and start again
    ]
    for over in bad_sessions:
        with pytest.raises(IntegrityError), engine.begin() as conn:
            session_row(conn, **over)
    with pytest.raises(DataError), engine.begin() as conn:
        session_row(conn, l="x" * 41, s=start + dt.timedelta(days=9))
    bad_rates: list[dict[str, Any]] = [
        {"d": dt.date(2026, 12, 2), "r": 0},
        {"d": dt.date(2026, 12, 2), "r": 100_001},
        {"d": dt.date(1999, 12, 31)},
        {},  # a second rate on the same date
    ]
    for over in bad_rates:
        with pytest.raises(IntegrityError), engine.begin() as conn:
            rate_row(conn, **over)
    insp = inspect(engine)
    assert {c["name"] for c in insp.get_columns("charge_session")} == {
        "id",
        "charger_label",
        "started_at",
        "ended_at",
        "energy_wh",
        "odometer_km_at_start",
        "created_at",
    }
    assert {c["name"] for c in insp.get_columns("charging_rate")} == {
        "id",
        "effective_from",
        "rate_centisen_per_kwh",
        "created_at",
    }
    assert "ix_charge_session_history" in {i["name"] for i in insp.get_indexes("charge_session")}
    unique = {u["name"]: u["column_names"] for u in insp.get_unique_constraints("charge_session")}
    assert unique == {"uq_charge_session_charger_label_started_at": ["charger_label", "started_at"]}
    assert "uq_charging_rate_effective_from" in {
        u["name"] for u in insp.get_unique_constraints("charging_rate")
    }
    engine.dispose()

    cfg = Config(str(API_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(API_ROOT / "alembic"))
    os.environ["DATABASE_URL"] = fresh_database_url
    try:
        command.downgrade(cfg, "0024")
        engine = create_engine(fresh_database_url)
        tables = set(inspect(engine).get_table_names())
        assert not {"charge_session", "charging_rate"} & tables
        assert "owner_mfa" in tables
        with engine.connect() as conn:
            assert (
                conn.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0024"
            )
        engine.dispose()
    finally:
        os.environ.pop("DATABASE_URL", None)
    run_migrations(fresh_database_url)
    run_migrations(fresh_database_url)
    engine = create_engine(fresh_database_url)
    assert {"charge_session", "charging_rate"} <= set(inspect(engine).get_table_names())
    engine.dispose()
