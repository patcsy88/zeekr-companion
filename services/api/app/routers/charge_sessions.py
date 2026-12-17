from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response, status

from app.openapi_docs import BAD_REQUEST, INTERNAL, NOT_FOUND, UNAUTHENTICATED, responses
from app.routers.deps import ChargeSessionServiceDep, require_auth
from app.schemas import (
    ChargeSessionDeleted,
    ChargeSessionImport,
    ChargeSessionImportResult,
    ChargeSessionPage,
    ChargeSessionSummary,
    PageLimit,
    YearMonth,
)

router = APIRouter(
    prefix="/charge-sessions", tags=["charge-sessions"], dependencies=[Depends(require_auth)]
)

Month = Annotated[
    YearMonth | None,
    Query(description="An Asia/Kuala_Lumpur calendar month, YYYY-MM, from 2000-01 to 2200-12"),
]
FromMonth = Annotated[
    YearMonth | None, Query(description="Inclusive YYYY-MM (Asia/Kuala_Lumpur month)")
]
ToMonth = Annotated[
    YearMonth | None, Query(description="Inclusive YYYY-MM (Asia/Kuala_Lumpur month)")
]


@router.post(
    "/import",
    response_model=ChargeSessionImportResult,
    responses=responses(BAD_REQUEST, UNAUTHENTICATED, INTERNAL),
)
def import_charge_sessions(
    body: ChargeSessionImport, service: ChargeSessionServiceDep
) -> ChargeSessionImportResult:
    return service.import_sessions(body)


@router.get(
    "",
    response_model=ChargeSessionPage,
    responses=responses(BAD_REQUEST, UNAUTHENTICATED, INTERNAL),
)
def list_charge_sessions(
    service: ChargeSessionServiceDep,
    limit: Annotated[PageLimit, Query(json_schema_extra={"minimum": 1, "maximum": 100})] = 50,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
    month: Month = None,
) -> ChargeSessionPage:
    return service.list(limit, cursor, month)


# Registered before `/{session_id}`.
@router.get(
    "/summary",
    response_model=ChargeSessionSummary,
    responses=responses(BAD_REQUEST, UNAUTHENTICATED, INTERNAL),
)
def charge_session_summary(
    service: ChargeSessionServiceDep, from_month: FromMonth = None, to_month: ToMonth = None
) -> ChargeSessionSummary:
    return service.summary(from_month, to_month)


@router.delete(
    "/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=responses(BAD_REQUEST, UNAUTHENTICATED, NOT_FOUND, INTERNAL),
)
def delete_charge_session(session_id: uuid.UUID, service: ChargeSessionServiceDep) -> Response:
    service.delete(session_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "",
    response_model=ChargeSessionDeleted,
    responses=responses(BAD_REQUEST, UNAUTHENTICATED, INTERNAL),
)
def delete_all_charge_sessions(
    service: ChargeSessionServiceDep,
    confirm: Annotated[
        Literal["delete_all"], Query(description="Must be `delete_all`, to confirm")
    ],
) -> ChargeSessionDeleted:
    return service.delete_all()
