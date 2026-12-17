from __future__ import annotations

import datetime as dt
import uuid
from typing import Any, cast

from sqlalchemy import CursorResult, delete, desc, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models import LiveReading


class LiveReadingRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def latest(self) -> LiveReading | None:
        row = self._session.scalars(
            select(LiveReading)
            .order_by(desc(LiveReading.observed_at), desc(LiveReading.id))
            .limit(1)
        ).first()
        self._session.expunge_all()
        self._session.rollback()
        return row

    def latest_odometer(self) -> tuple[int, dt.datetime] | None:
        """The newest reading's odometer and observed time, as plain values. Unlike `latest`, it
        does not detach other rows held by the session, so reminders can call it mid-request."""
        row = self._session.execute(
            select(LiveReading.odometer_km, LiveReading.observed_at)
            .where(LiveReading.odometer_km.is_not(None))
            .order_by(desc(LiveReading.observed_at), desc(LiveReading.id))
            .limit(1)
        ).first()
        self._session.rollback()
        if row is None or row[0] is None:
            return None
        return row[0], row[1]

    def odometer_anchor(
        self, started_at: dt.datetime, ended_at: dt.datetime, window: dt.timedelta
    ) -> int | None:
        """The odometer for a charging session (FR-13, AC-117): that of the earliest stored reading
        with an odometer from `started_at` to `ended_at` inclusive; otherwise that of the reading
        nearest to `started_at` within `window` (inclusive), the earlier on a tie. None when there
        is neither. Part of the caller's transaction: it does not end it."""
        during = self._session.execute(
            select(LiveReading.odometer_km)
            .where(
                LiveReading.odometer_km.is_not(None),
                LiveReading.observed_at >= started_at,
                LiveReading.observed_at <= ended_at,
            )
            .order_by(LiveReading.observed_at)
            .limit(1)
        ).first()
        if during is not None:
            return during[0]
        before = self._session.execute(
            select(LiveReading.odometer_km, LiveReading.observed_at)
            .where(
                LiveReading.odometer_km.is_not(None),
                LiveReading.observed_at < started_at,
                LiveReading.observed_at >= started_at - window,
            )
            .order_by(desc(LiveReading.observed_at))
            .limit(1)
        ).first()
        after = self._session.execute(
            select(LiveReading.odometer_km, LiveReading.observed_at)
            .where(
                LiveReading.odometer_km.is_not(None),
                LiveReading.observed_at > ended_at,
                LiveReading.observed_at <= started_at + window,
            )
            .order_by(LiveReading.observed_at)
            .limit(1)
        ).first()
        if before is None:
            return None if after is None else after[0]
        if after is None or started_at - before[1] <= after[1] - started_at:
            return before[0]
        return after[0]

    def store(self, values: dict[str, Any], keep_after: dt.datetime) -> bool:
        """Insert unless a row with the same `observed_at` exists. When a row is stored, rows with
        `observed_at` before `keep_after` are deleted in the same transaction."""
        stmt = (
            pg_insert(LiveReading)
            .values(id=uuid.uuid4(), **values)
            .on_conflict_do_nothing(index_elements=[LiveReading.observed_at])
            .returning(LiveReading.id)
        )
        try:
            inserted = self._session.execute(stmt).scalar_one_or_none() is not None
            if inserted:
                self._session.execute(
                    delete(LiveReading).where(LiveReading.observed_at < keep_after)
                )
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise
        return inserted

    def prune(self, keep_after: dt.datetime) -> None:
        """Delete rows with `observed_at` before `keep_after`."""
        try:
            self._session.execute(delete(LiveReading).where(LiveReading.observed_at < keep_after))
            self._session.commit()
        except Exception:
            self._session.rollback()
            raise

    def list(self, limit: int, since: dt.datetime | None) -> list[LiveReading]:
        stmt = select(LiveReading).order_by(desc(LiveReading.observed_at), desc(LiveReading.id))
        if since is not None:
            stmt = stmt.where(LiveReading.observed_at >= since)
        rows = list(self._session.scalars(stmt.limit(limit)))
        self._session.expunge_all()
        self._session.rollback()
        return rows

    def delete_all(self) -> int:
        result = cast("CursorResult[Any]", self._session.execute(delete(LiveReading)))
        self._session.commit()
        return int(result.rowcount)
