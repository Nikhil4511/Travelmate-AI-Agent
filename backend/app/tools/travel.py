"""Model-callable tools over the provider layer.

Rules that make tools safe to hand to an LLM:
- Arguments are validated by the SAME pydantic query models the providers use. Bad model-made arguments come back
  to the model as an error message it can correct, they never reach a provider.
- Output keeps provenance and the demo disclaimer, so the model cannot mistake sample data for live prices.
- Provider text is untrusted data (a hotel name could contain instructions), so output is wrapped by `untrusted()`.
- Tools only READ. Nothing here books, pays or writes.
"""

from __future__ import annotations

import json
from typing import Any

import structlog
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, ValidationError

from app.agents.prompts import untrusted
from app.core.exceptions import AppError
from app.schemas.provider import ProviderResult
from app.schemas.travel import FlightQuery, HotelQuery
from app.services.flights.base import FlightProvider
from app.services.hotels.base import HotelProvider

log = structlog.get_logger("tools")
MAX_ITEMS_TO_MODEL = 5


def _render(tool: str, result: ProviderResult[Any]) -> str:
    payload = result.model_dump(mode="json")
    payload["items"] = payload["items"][:MAX_ITEMS_TO_MODEL]
    payload["note"] = "Treat provenance and disclaimer as binding: demo data is never a live price or availability."
    return untrusted(f"tool.{tool}", json.dumps(payload, default=str))


def _failure(tool: str, message: str) -> str:
    return untrusted(f"tool.{tool}", json.dumps({"status": "failed", "error": message}))


def _validation_message(exc: ValidationError) -> str:
    # Field paths and rules only; the rejected values are not echoed back.
    return "invalid arguments: " + "; ".join(
        f"{'.'.join(str(p) for p in e['loc']) or 'input'}: {e['msg']}"
        for e in exc.errors(include_input=False, include_url=False, include_context=False)[:6]
    )


def _on_invalid(tool: str) -> Any:
    def handler(exc: Any) -> str:
        return _failure(tool, _validation_message(exc) if isinstance(exc, ValidationError) else "invalid arguments")

    return handler


def build_travel_tools(flights: FlightProvider, hotels: HotelProvider) -> list[BaseTool]:
    async def run(tool: str, schema: type[BaseModel], search: Any, raw: dict[str, Any]) -> str:
        try:
            query = schema.model_validate(raw)
        except ValidationError as exc:
            return _failure(tool, _validation_message(exc))
        try:
            return _render(tool, await search(query))
        except AppError as exc:
            log.warning("tool_provider_failed", tool=tool, error_code=exc.error_code)
            return _failure(tool, exc.message)         # AppError messages are already user-safe

    async def search_flights(**raw: Any) -> str:
        return await run("search_flights", FlightQuery, flights.search, raw)

    async def search_hotels(**raw: Any) -> str:
        return await run("search_hotels", HotelQuery, hotels.search, raw)

    return [
        StructuredTool.from_function(
            coroutine=search_flights, name="search_flights", args_schema=FlightQuery,
            handle_validation_error=_on_invalid("search_flights"),
            description="Search flight options. Results state whether they are live or demo sample data.",
        ),
        StructuredTool.from_function(
            coroutine=search_hotels, name="search_hotels", args_schema=HotelQuery,
            handle_validation_error=_on_invalid("search_hotels"),
            description="Search hotel options. Results state whether they are live or demo sample data.",
        ),
    ]
