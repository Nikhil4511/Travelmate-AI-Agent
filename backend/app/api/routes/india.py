"""India-only check, usable before sign-in so the landing page can answer straight away."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from app.api.dependencies.auth import ip_rate_limit
from app.services.india import INDIA_ONLY_MESSAGE, check_places

router = APIRouter(prefix="/india", tags=["india"])


class SuggestionOut(BaseModel):
    name: str
    why: str


class IndiaCheckOut(BaseModel):
    ok: bool
    message: str = ""
    suggestions: list[SuggestionOut] = []


@router.get("/check", response_model=IndiaCheckOut, dependencies=[Depends(ip_rate_limit)])
async def india_check(request: Request, destination: Annotated[str, Query(max_length=200)] = "",
                      origin: Annotated[str, Query(max_length=200)] = "") -> IndiaCheckOut:
    verdict = await check_places(request.app.state.geocoder, destination=destination, origin=origin)
    if verdict.ok:
        return IndiaCheckOut(ok=True)
    return IndiaCheckOut(ok=False, message=verdict.message or INDIA_ONLY_MESSAGE,
                         suggestions=[SuggestionOut(name=s.name, why=s.why) for s in verdict.suggestions])
