from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

from sqlalchemy import delete, desc, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import ChargingRate

_CAP_LOCK_KEY = 726_008  # arbitrary app-level advisory lock id for the rate cap


class RateCapReached(Exception):  # noqa: N818
    """The charging_rate table is full."""


class ChargingRateRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, rate_id: uuid.UUID) -> ChargingRate | None:
        row = self._session.get(ChargingRate, rate_id, populate_existing=True)
        self._session.expunge_all()
        self._session.rollback()
        return row

    def get_by_date(self, effective_from: dt.date) -> ChargingRate | None:
        row = self._session.scalars(
            select(ChargingRate).where(ChargingRate.effective_from == effective_from)
        ).first()
        self._session.expunge_all()
        self._session.rollback()
        return row

    def insert_if_absent(self, values: dict[str, Any], max_rows: int) -> ChargingRate | None:
        """Insert unless the id exists or another rate starts on the same date; None then. The
        count check and the insert share one transaction guarded by an advisory lock, so
        concurrent creates cannot exceed the cap. Raises RateCapReached when the table is full
        and the id is new."""
        self._session.execute(select(func.pg_advisory_xact_lock(_CAP_LOCK_KEY)))
        n = self._session.execute(select(func.count()).select_from(ChargingRate)).scalar_one()
        exists = self._session.get(ChargingRate, values["id"], populate_existing=True)
        if exists is None and n >= max_rows:
            self._session.rollback()
            raise RateCapReached
        stmt = (
            pg_insert(ChargingRate)
            .values(**values)
            .on_conflict_do_nothing()
            .returning(ChargingRate)
            .execution_options(populate_existing=True)
        )
        row = self._session.execute(stmt).scalar_one_or_none()
        self._session.commit()
        return row

    def delete(self, rate_id: uuid.UUID) -> bool:
        result = self._session.execute(
            delete(ChargingRate).where(ChargingRate.id == rate_id).returning(ChargingRate.id)
        )
        deleted = result.first() is not None
        self._session.commit()
        return deleted

    def list_newest_first(self) -> list[ChargingRate]:
        rows = list(
            self._session.scalars(select(ChargingRate).order_by(desc(ChargingRate.effective_from)))
        )
        self._session.expunge_all()
        self._session.rollback()
        return rows

    def table_rows(self) -> list[tuple[dt.date, int]]:
        """(effective_from, rate) of every rate, oldest first, as plain values."""
        rows = self._session.execute(
            select(ChargingRate.effective_from, ChargingRate.rate_centisen_per_kwh).order_by(
                ChargingRate.effective_from
            )
        )
        out = [(d, int(rate)) for d, rate in rows]
        self._session.rollback()
        return out
