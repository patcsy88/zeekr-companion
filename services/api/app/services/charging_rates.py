"""The owner's flat home charging rate (FR-13 Phase A). A rate is never edited. Changing, adding or
deleting one touches no session and no expense: costs are computed on every read."""

from __future__ import annotations

import uuid

from app.errors import Conflict, FieldIssue, InvalidInput, NotFound
from app.repositories.charging_rates import ChargingRateRepository, RateCapReached
from app.schemas import MAX_CHARGING_RATES, ChargingRateCreate, ChargingRateList, ChargingRateOut


class ChargingRateService:
    def __init__(self, repo: ChargingRateRepository) -> None:
        self._repo = repo

    def create(self, data: ChargingRateCreate) -> tuple[ChargingRateOut, bool]:
        """Idempotent on id. Returns (rate, created). A second rate on one date is a conflict."""
        values = data.model_dump()
        for _ in range(2):
            existing = self._repo.get(data.id)
            if existing is not None:
                if (
                    existing.effective_from == data.effective_from
                    and existing.rate_centisen_per_kwh == data.rate_centisen_per_kwh
                ):
                    return ChargingRateOut.model_validate(existing), False
                raise Conflict("A rate with this id already exists with different content.")
            try:
                inserted = self._repo.insert_if_absent(values, MAX_CHARGING_RATES)
            except RateCapReached:
                raise InvalidInput(
                    "Request failed validation.",
                    [FieldIssue("body", f"at most {MAX_CHARGING_RATES} rates are allowed")],
                ) from None
            if inserted is not None:
                return ChargingRateOut.model_validate(inserted), True
            # Not inserted: the id or the date was taken. Another rate on the date is the
            # conflict; the same id (a simultaneous replay) is settled by the next pass.
            on_date = self._repo.get_by_date(data.effective_from)
            if on_date is not None and on_date.id != data.id:
                raise Conflict("A rate already starts on this date.")
        raise Conflict("Could not create the rate; please retry.")

    def list(self) -> ChargingRateList:
        return ChargingRateList(
            items=[ChargingRateOut.model_validate(r) for r in self._repo.list_newest_first()]
        )

    def delete(self, rate_id: uuid.UUID) -> None:
        if not self._repo.delete(rate_id):
            raise NotFound("Rate not found.")
