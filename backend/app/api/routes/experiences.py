"""Traveller experiences (posted by real users) and web research for a destination."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import current_auth
from app.api.dependencies.db import get_db
from app.core.exceptions import NotFound, ServiceUnavailable
from app.models import TravelExperience, User
from app.schemas.experiences import ExperienceIn, ExperienceOut, ResearchOut, destination_key
from app.services.auth import AuthContext
from app.services.destinations import picture, related_picture
from app.services.images.wikipedia import PlaceImage
from app.services.research import local_research

router = APIRouter(tags=["community"])
_ctx = Depends(current_auth)
_db = Depends(get_db)
POSTS_PER_HOUR = 10
RESEARCH_PER_HOUR = 20
PAGE = 50


def _out(row: TravelExperience, author: str | None, user_id: uuid.UUID) -> ExperienceOut:
    return ExperienceOut(id=row.id, destination=row.destination, title=row.title, body=row.body, rating=row.rating,
                         visited_on=row.visited_on, author=(author or "Traveller")[:80], created_at=row.created_at,
                         mine=row.user_id == user_id)


@router.post("/experiences", status_code=status.HTTP_201_CREATED, response_model=ExperienceOut)
async def post_experience(body: ExperienceIn, request: Request, ctx: AuthContext = _ctx,
                          db: AsyncSession = _db) -> ExperienceOut:
    await request.app.state.rate_limiter.check(f"exp-post:{ctx.user.id}", limit=POSTS_PER_HOUR, window_seconds=3600)
    row = TravelExperience(user_id=ctx.user.id, destination=body.destination,
                           destination_key=destination_key(body.destination), title=body.title, body=body.body,
                           rating=body.rating, visited_on=body.visited_on)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return _out(row, ctx.user.display_name, ctx.user.id)


@router.get("/experiences", response_model=list[ExperienceOut])
async def list_experiences(destination: str = Query(min_length=2, max_length=120), ctx: AuthContext = _ctx,
                           db: AsyncSession = _db) -> list[ExperienceOut]:
    rows = (await db.execute(
        select(TravelExperience, User.display_name).join(User, User.id == TravelExperience.user_id)
        .where(TravelExperience.destination_key == destination_key(destination))
        .order_by(TravelExperience.created_at.desc()).limit(PAGE))).all()
    return [_out(r, name, ctx.user.id) for r, name in rows]


@router.get("/experiences/mine", response_model=list[ExperienceOut])
async def my_experiences(ctx: AuthContext = _ctx, db: AsyncSession = _db) -> list[ExperienceOut]:
    rows = (await db.execute(
        select(TravelExperience).where(TravelExperience.user_id == ctx.user.id)
        .order_by(TravelExperience.created_at.desc()).limit(PAGE))).scalars().all()
    return [_out(r, ctx.user.display_name, ctx.user.id) for r in rows]


@router.delete("/experiences/{experience_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_experience(experience_id: uuid.UUID, ctx: AuthContext = _ctx, db: AsyncSession = _db) -> None:
    result = await db.execute(delete(TravelExperience).where(TravelExperience.id == experience_id,
                                                              TravelExperience.user_id == ctx.user.id))
    await db.commit()
    if result.rowcount == 0:  # type: ignore[attr-defined]
        raise NotFound("Experience not found.")


@router.get("/research/local", response_model=ResearchOut)
async def research_local(request: Request, destination: str = Query(min_length=2, max_length=120),
                         ctx: AuthContext = _ctx) -> ResearchOut:
    web = request.app.state.web_search
    if web is None:
        raise ServiceUnavailable("Web search is turned off on this server (WEB_SEARCH_PROVIDER=none).")
    await request.app.state.rate_limiter.check(f"research:{ctx.user.id}", limit=RESEARCH_PER_HOUR,
                                               window_seconds=3600)
    return await local_research(web, destination.strip())


@router.get("/research/images", response_model=list[PlaceImage])
async def place_images(request: Request, name: Annotated[list[str], Query(min_length=1, max_length=6)],
                       ctx: AuthContext = _ctx) -> list[PlaceImage]:
    images = request.app.state.images
    await request.app.state.rate_limiter.check(f"images:{ctx.user.id}", limit=60, window_seconds=3600)
    return await images.images([n[:120] for n in name])


@router.get("/research/destination-image", response_model=PlaceImage | None)
async def destination_image(request: Request, name: Annotated[str, Query(min_length=2, max_length=120)],
                            near: Annotated[str | None, Query(max_length=80)] = None,
                            hint: Annotated[str | None, Query(max_length=40)] = None,
                            ctx: AuthContext = _ctx) -> PlaceImage | None:
    """One picture for the place the traveller is planning (Wikipedia first, DuckDuckGo images as the fallback).

    With `near` (the trip's destination) a picture is returned only if its source text is about that destination.
    """
    await request.app.state.rate_limiter.check(f"dest-img:{ctx.user.id}", limit=240, window_seconds=3600)
    if near and near.strip():
        return await related_picture(request.app.state.images, request.app.state.ddg_images, name.strip(), near.strip(),
                                     (hint or "").strip())
    return await picture(request.app.state.images, request.app.state.ddg_images, name.strip(),
                         f"{name.strip()} India travel")
