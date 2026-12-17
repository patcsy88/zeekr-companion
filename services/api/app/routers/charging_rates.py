from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Response, status

from app.openapi_docs import (
    BAD_REQUEST,
    CONFLICT_RATE,
    INTERNAL,
    NOT_FOUND,
    UNAUTHENTICATED,
    responses,
)
from app.routers.deps import ChargingRateServiceDep, require_auth
from app.schemas import ChargingRateCreate, ChargingRateList, ChargingRateOut

router = APIRouter(
    prefix="/charging-rates", tags=["charging-rates"], dependencies=[Depends(require_auth)]
)


@router.get(
    "",
    response_model=ChargingRateList,
    responses=responses(UNAUTHENTICATED, INTERNAL),
)
def list_charging_rates(service: ChargingRateServiceDep) -> ChargingRateList:
    return service.list()


@router.post(
    "",
    response_model=ChargingRateOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {"model": ChargingRateOut, "description": "Identical replay of an existing rate"},
        **responses(BAD_REQUEST, UNAUTHENTICATED, CONFLICT_RATE, INTERNAL),
    },
)
def create_charging_rate(
    body: ChargingRateCreate, response: Response, service: ChargingRateServiceDep
) -> ChargingRateOut:
    rate, created = service.create(body)
    if not created:
        response.status_code = status.HTTP_200_OK
    return rate


@router.delete(
    "/{rate_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=responses(BAD_REQUEST, UNAUTHENTICATED, NOT_FOUND, INTERNAL),
)
def delete_charging_rate(rate_id: uuid.UUID, service: ChargingRateServiceDep) -> Response:
    service.delete(rate_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
