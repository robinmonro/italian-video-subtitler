"""GET /api/costs: month-to-date spend vs the cap (reads cached data only; no network)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from app import costs
from app.auth import Session, require_session, settings_of

router = APIRouter()


@router.get("/costs")
def get_costs(
    request: Request, response: Response, session: Session = Depends(require_session)
) -> dict:
    response.headers["cache-control"] = "no-store"
    return costs.summary(settings_of(request))
