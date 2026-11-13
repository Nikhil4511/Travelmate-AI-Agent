"""Plan-grounded chat. Answers come from the saved plan only; demo values never reach the model as real figures."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.prompts import load_prompt, untrusted
from app.core.exceptions import NotFound, ServiceUnavailable
from app.llm import LLMGateway
from app.models import Conversation, Message, PlanningRun, Trip
from app.observability import trace_scope

MAX_MESSAGE_CHARS = 1_000
HISTORY_TURNS = 6
MAX_REPLY_CHARS = 1_500


def plan_summary(plan: dict[str, Any]) -> str:
    """A compact, text-only view of the plan. Demo money amounts are deliberately left out."""
    lines: list[str] = []
    req = plan.get("request") or {}
    lines.append(f"Trip: {req.get('destination')} from {req.get('start_date')} to {req.get('end_date')}, "
                 f"{req.get('travelers')} traveller(s).")
    places = {p["place_id"]: p for p in (plan.get("places") or {}).get("places", []) if "place_id" in p}
    for day in (plan.get("itinerary") or {}).get("days", []):
        lines.append(f"Day {day.get('day_number')}:")
        for act in day.get("activities", []):
            place = places.get(act.get("place_id"))
            where = f" at {place['name']}" if place else ""
            lines.append(f"  {act.get('start_time')}-{act.get('end_time')} {act.get('title')}{where}")
    for item in (plan.get("weather") or {}).get("days", []):
        w = item.get("weather", {})
        tag = "" if w.get("provenance") in ("live", "cached_live") else " (estimate)"
        lines.append(f"Weather {w.get('day')}: {w.get('condition')}, "
                     f"{w.get('temp_min_c')} to {w.get('temp_max_c')} C{tag}")
    for opt in (plan.get("flights") or {}).get("options", []):
        sample = " (sample, no price)" if opt.get("provenance") == "demo" else ""
        lines.append(f"Flight option: {opt.get('airline')} {opt.get('flight_number')}{sample}")
    for hotel in ((plan.get("hotels") or {}).get("hotels") or []):
        name = (hotel.get("option") or hotel).get("name")
        lines.append(f"Hotel option: {name} (sample, no price)")
    budget = plan.get("budget") or {}
    if budget and not budget.get("contains_demo_data"):
        lines.append(f"Budget: total {budget.get('total')} {budget.get('currency')} of {budget.get('budget')}.")
    elif budget:
        lines.append("Budget: not available (it includes sample prices).")
    lines.extend(f"Note: {w}" for w in plan.get("warnings", [])[:8])
    return "\n".join(lines)[:6_000]


class ChatService:
    def __init__(self, db: AsyncSession, gateway: LLMGateway | None) -> None:
        self._db, self._gateway = db, gateway

    async def _conversation(self, user_id: uuid.UUID, trip_id: uuid.UUID, *, create: bool) -> Conversation | None:
        trip = (await self._db.execute(select(Trip).where(Trip.id == trip_id, Trip.user_id == user_id))
                ).scalar_one_or_none()
        if trip is None:
            raise NotFound("Trip not found.")
        convo = (await self._db.execute(
            select(Conversation).where(Conversation.user_id == user_id, Conversation.trip_id == trip_id)
            .order_by(Conversation.created_at).limit(1))).scalar_one_or_none()
        if convo is None and create:
            convo = Conversation(user_id=user_id, trip_id=trip_id)
            self._db.add(convo)
            await self._db.flush()
        return convo

    async def history(self, user_id: uuid.UUID, trip_id: uuid.UUID, limit: int = 50) -> list[Message]:
        convo = await self._conversation(user_id, trip_id, create=False)
        if convo is None:
            return []
        rows = (await self._db.execute(select(Message).where(Message.conversation_id == convo.id)
                                       .order_by(Message.created_at.desc()).limit(limit))).scalars().all()
        return list(reversed(rows))

    async def latest_plan(self, trip_id: uuid.UUID) -> dict[str, Any] | None:
        run = (await self._db.execute(
            select(PlanningRun).where(PlanningRun.trip_id == trip_id, PlanningRun.status == "completed",
                                      PlanningRun.plan.is_not(None))
            .order_by(PlanningRun.started_at.desc()).limit(1))).scalar_one_or_none()
        return run.plan if run else None

    async def send(self, user_id: uuid.UUID, trip_id: uuid.UUID, text: str) -> tuple[Message, Message]:
        if self._gateway is None:
            raise ServiceUnavailable("Chat is not enabled on this server.")
        convo = await self._conversation(user_id, trip_id, create=True)
        if convo is None:
            raise NotFound("Trip not found.")
        plan = await self.latest_plan(trip_id)
        if plan is None:
            raise NotFound("Plan this trip first, then you can ask questions about it.")
        prior = await self.history(user_id, trip_id, limit=HISTORY_TURNS)
        history = "\n".join(f"{m.role}: {m.content[:300]}" for m in prior) or "(none)"
        with trace_scope("trip_chat", travelmate_trip_id=str(trip_id)):
            result = await self._gateway.text(
                load_prompt("trip_chat", 1),
                {"plan": untrusted("saved_plan", plan_summary(plan)), "history": untrusted("chat_history", history),
                 "message": untrusted("traveller", text)},
                node="chat")
        reply = result.data.strip()[:MAX_REPLY_CHARS] or "I could not come up with an answer. Please rephrase."
        now = datetime.now(UTC)           # explicit and distinct: server-side now() is identical within one transaction
        user_msg = Message(conversation_id=convo.id, role="user", content=text, created_at=now)
        bot_msg = Message(conversation_id=convo.id, role="assistant", content=reply,
                          created_at=now + timedelta(milliseconds=1))
        self._db.add_all([user_msg, bot_msg])
        await self._db.commit()
        return user_msg, bot_msg
