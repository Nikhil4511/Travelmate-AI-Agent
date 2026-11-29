"""Public destination catalogue and pictures (no sign-in: the home page shows them to visitors)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request

from app.api.dependencies.auth import ip_rate_limit
from app.services.destinations import BY_SLUG, DestinationOut, destination_cards, picture
from app.services.images.wikipedia import PlaceImage

router = APIRouter(prefix="/destinations", tags=["destinations"], dependencies=[Depends(ip_rate_limit)])


@router.get("", response_model=list[DestinationOut])
async def list_destinations(request: Request) -> list[DestinationOut]:
    return await destination_cards(request.app.state.images, request.app.state.ddg_images)


@router.get("/pictures", response_model=list[PlaceImage])
async def highlight_pictures(request: Request, slug: Annotated[str, Query(max_length=40)]) -> list[PlaceImage]:
    dest = BY_SLUG.get(slug)
    if dest is None:
        return []
    found = [await picture(request.app.state.images, request.app.state.ddg_images, h,
                           f"{h} {dest.name} India") for h in dest.highlights]
    return [f for f in found if f is not None]


