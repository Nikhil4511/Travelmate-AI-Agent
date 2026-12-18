"""Planning runs (queued for the worker, polled by the client) and plan-grounded chat.

Every route is scoped to the authenticated user: a run or trip owned by someone else looks like a missing one.
"""

from __future__ import annotations

import uuid

import structlog
from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies.auth import current_auth
from app.api.dependencies.db import get_db
from app.core.exceptions import NotFound, ServiceUnavailable
from app.models import PlanningRun, Trip
from app.schemas.runs import AnswerIn, ChatIn, ChatTurn, MessageOut, PlanOut, RunDetail, RunOut
from app.services.auth import AuthContext
from app.services.chat import ChatService
from app.services.planning import PlanningRunner

router = APIRouter(tags=["runs"])
log = structlog.get_logger("runs")
_ctx = Depends(current_auth)
_db = Depends(get_db)
CHAT_PER_MINUTE = 20


def _runner(request: Request, db: AsyncSession) -> PlanningRunner:
    return PlanningRunner(db, request.app.state.settings)


def _require_planning(request: Request) -> None:
    if not request.app.state.settings.llm_enabled:
        raise ServiceUnavailable("Planning is not enabled on this server (LLM_ENABLED is off).")


async def _own_trip(db: AsyncSession, ctx: AuthContext, trip_id: uuid.UUID) -> Trip:
    trip = (await db.execute(select(Trip).where(Trip.id == trip_id, Trip.user_id == ctx.user.id))).scalar_one_or_none()
    if trip is None:
        raise NotFound("Trip not found.")
    return trip


@router.post("/trips/{trip_id}/runs", status_code=status.HTTP_202_ACCEPTED, response_model=RunOut)
async def start_run(trip_id: uuid.UUID, request: Request, ctx: AuthContext = _ctx, db: AsyncSession = _db) -> RunOut:
    _require_planning(request)
    run = await _runner(request, db).create_run(user_id=ctx.user.id, trip_id=trip_id)
    try:
        await request.app.state.queue.enqueue("run_planning", str(run.id))
    except ServiceUnavailable:
        await _runner(request, db).mark_failed(run.id, "The planning queue was unavailable.")
        raise
    return RunOut.model_validate(run)


@router.get("/trips/{trip_id}/runs/latest", response_model=RunOut)
async def latest_run(trip_id: uuid.UUID, ctx: AuthContext = _ctx, db: AsyncSession = _db) -> RunOut:
    await _own_trip(db, ctx, trip_id)
    run = (await db.execute(select(PlanningRun).where(PlanningRun.trip_id == trip_id)
                            .order_by(PlanningRun.started_at.desc()).limit(1))).scalar_one_or_none()
    if run is None:
        raise NotFound("This trip has no planning runs yet.")
    return RunOut.model_validate(run)


@router.get("/trips/{trip_id}/plan", response_model=PlanOut)
async def trip_plan(trip_id: uuid.UUID, ctx: AuthContext = _ctx, db: AsyncSession = _db) -> PlanOut:
    await _own_trip(db, ctx, trip_id)
    run = (await db.execute(
        select(PlanningRun).where(PlanningRun.trip_id == trip_id, PlanningRun.status == "completed",
                                  PlanningRun.plan.is_not(None)).order_by(PlanningRun.started_at.desc()).limit(1)
    )).scalar_one_or_none()
    if run is None or run.plan is None:
        raise NotFound("This trip has no plan yet.")
    return PlanOut(run_id=run.id, plan_status=run.plan_status, plan=run.plan)


@router.get("/runs/{run_id}", response_model=RunDetail)
async def get_run(run_id: uuid.UUID, request: Request, ctx: AuthContext = _ctx, db: AsyncSession = _db) -> RunDetail:
    run = await _runner(request, db).run_row(user_id=ctx.user.id, run_id=run_id)
    return RunDetail.model_validate(run)


@router.post("/runs/{run_id}/answer", status_code=status.HTTP_202_ACCEPTED, response_model=RunOut)
async def answer_run(run_id: uuid.UUID, body: AnswerIn, request: Request, ctx: AuthContext = _ctx,
                     db: AsyncSession = _db) -> RunOut:
    _require_planning(request)
    runner = _runner(request, db)
    run = await runner.queue_answer(user_id=ctx.user.id, run_id=run_id)
    try:
        await request.app.state.queue.enqueue("resume_planning", str(run.id), body.answer)
    except ServiceUnavailable:
        await runner.mark_failed(run.id, "The planning queue was unavailable.")
        raise
    return RunOut.model_validate(run)


def _chat(request: Request, db: AsyncSession) -> ChatService:
    return ChatService(db, request.app.state.gateway, request.app.state.web_search)


@router.get("/trips/{trip_id}/chat", response_model=list[MessageOut])
async def chat_history(trip_id: uuid.UUID, request: Request, ctx: AuthContext = _ctx,
                       db: AsyncSession = _db) -> list[MessageOut]:
    return [MessageOut.model_validate(m) for m in await _chat(request, db).history(ctx.user.id, trip_id)]


@router.post("/trips/{trip_id}/chat", response_model=ChatTurn)
async def chat_send(trip_id: uuid.UUID, body: ChatIn, request: Request, ctx: AuthContext = _ctx,
                    db: AsyncSession = _db) -> ChatTurn:
    limiter, limits = request.app.state.rate_limiter, request.app.state.settings
    await limiter.check(f"chat:{ctx.user.id}", limit=CHAT_PER_MINUTE, window_seconds=60)
    await limiter.check(f"chat-day:{ctx.user.id}", limit=limits.user_daily_chat_limit, window_seconds=86_400)
    user_msg, bot_msg = await _chat(request, db).send(ctx.user.id, trip_id, body.message.strip())
    return ChatTurn(user=MessageOut.model_validate(user_msg), assistant=MessageOut.model_validate(bot_msg))
