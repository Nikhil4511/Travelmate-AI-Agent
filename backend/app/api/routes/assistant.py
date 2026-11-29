"""Chat assistant that can also plan a trip from one sentence."""

from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import current_auth
from app.api.dependencies.db import get_db
from app.api.routes.india import SuggestionOut
from app.core.exceptions import ServiceUnavailable
from app.repositories.trips import TripRepository
from app.schemas.trip import TripCreate
from app.services.assistant import Assistant
from app.services.auth import AuthContext
from app.services.destinations import warm
from app.services.planning import PlanningRunner

router = APIRouter(prefix="/assistant", tags=["assistant"])
PER_MINUTE = 10


class AssistantIn(BaseModel):
    message: str = Field(min_length=1, max_length=4_000)


class AssistantOut(BaseModel):
    reply: str
    suggestions: list[SuggestionOut] = []
    trip_id: uuid.UUID | None = None
    run_id: uuid.UUID | None = None


@router.post("", response_model=AssistantOut)
async def ask(body: AssistantIn, request: Request, background: BackgroundTasks,  # noqa: PLR0913
              ctx: AuthContext = Depends(current_auth),  # noqa: B008
              db: AsyncSession = Depends(get_db)) -> AssistantOut:  # noqa: B008
    state, settings = request.app.state, request.app.state.settings
    await state.rate_limiter.check(f"assistant:{ctx.user.id}", limit=PER_MINUTE, window_seconds=60)
    await state.rate_limiter.check(f"chat-day:{ctx.user.id}", limit=settings.user_daily_chat_limit,
                                   window_seconds=86_400)
    answer = await Assistant(state.gateway, state.web_search, state.geocoder).reply(body.message.strip())
    out = AssistantOut(reply=answer.text,
                       suggestions=[SuggestionOut(name=s.name, why=s.why) for s in answer.suggestions])
    if answer.plan is None or answer.start is None:
        return out
    if not settings.llm_enabled:
        raise ServiceUnavailable("Planning is not enabled on this server (LLM_ENABLED is off).")
    plan = answer.plan
    trip = await TripRepository(db, ctx.user.id, max_trips=settings.max_trips_per_user).create(TripCreate(
        title=f"{plan.origin} to {plan.destination}", destination_name=plan.destination or "", origin=plan.origin,
        start_date=answer.start, end_date=answer.start + timedelta(days=plan.days - 1), adults=2, currency="INR",
        preferences={**({"travel_class": plan.cabin} if plan.cabin != "economy" else {}),
                     **({"trip_type": "one_way"} if plan.trip_type == "one_way" else {})}))
    background.add_task(warm, state.images, state.ddg_images, plan.destination or "")
    run = await PlanningRunner(db, settings).create_run(user_id=ctx.user.id, trip_id=trip.id)
    try:
        await state.queue.enqueue("run_planning", str(run.id))
    except ServiceUnavailable:
        await PlanningRunner(db, settings).mark_failed(run.id, "The planning queue was unavailable.")
        raise
    out.trip_id, out.run_id = trip.id, run.id
    return out
