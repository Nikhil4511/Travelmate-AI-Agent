"""FastAPI application factory.

Run with:  uvicorn app.main:create_app --factory
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from redis.asyncio import Redis

from app import __version__
from app.api.routes import admin, assistant, auth, destinations, experiences, health, india, payments, runs, trips
from app.core.config import Settings, get_settings
from app.core.error_handlers import register_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.core.security import PasswordService
from app.database.session import create_engine, create_session_factory
from app.llm import LLMGateway
from app.middleware.body_limit import BodySizeLimitMiddleware
from app.middleware.request_context import RequestContextMiddleware, SecurityHeadersMiddleware
from app.observability import configure_tracing, get_tracing
from app.services.auth import AuthService
from app.services.cache import RedisCache
from app.services.destinations import destination_cards
from app.services.email import LogOnlyEmailSender
from app.services.external import ExternalApiClient
from app.services.geocoding.chain import ChainedGeocoder
from app.services.geocoding.nominatim import NominatimGeocoder
from app.services.geocoding.open_meteo import OpenMeteoGeocoder
from app.services.images.ddg import DuckDuckGoImages
from app.services.images.wikipedia import WikipediaImages
from app.services.payments.razorpay import RazorpayPayments
from app.services.queue import ArqQueue
from app.services.rate_limit import RateLimiter
from app.services.registry import build_web_search

logger = get_logger(__name__)


async def _prewarm_ideas(app: FastAPI) -> None:
    """Fetch the home-page pictures once at start-up so the first visitor does not wait for them."""
    try:
        await destination_cards(app.state.images, app.state.ddg_images)
    except Exception:  # noqa: BLE001 - best effort
        return


def create_app(settings: Settings | None = None) -> FastAPI:
    # With no argument (production/uvicorn) settings are validated and the process fails fast.
    # Tests pass an explicit Settings object.
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = create_engine(settings.database_url)
        redis = Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=2)
        app.state.engine = engine
        app.state.session_factory = create_session_factory(engine)
        app.state.redis = redis
        app.state.rate_limiter = RateLimiter(redis)
        app.state.auth_service = AuthService(
            settings, app.state.session_factory, PasswordService(settings), app.state.rate_limiter,
            LogOnlyEmailSender(settings),
        )
        configure_tracing(settings)
        app.state.queue = ArqQueue(settings.redis_url)
        app.state.gateway = LLMGateway(settings) if settings.llm_enabled else None
        search_client = ExternalApiClient("tavily", user_agent=settings.nominatim_user_agent,
                                          timeout_seconds=settings.provider_timeout_seconds, max_retries=1)
        pay_client = None
        app.state.payments = None
        if settings.payment_provider == "razorpay":
            pay_client = ExternalApiClient("razorpay", user_agent=settings.nominatim_user_agent,
                                           timeout_seconds=settings.provider_timeout_seconds, max_retries=1)
            app.state.payments = RazorpayPayments(
                pay_client, key_id=settings.razorpay_key_id, key_secret=settings.razorpay_key_secret.get_secret_value(),
                webhook_secret=settings.razorpay_webhook_secret.get_secret_value())
        app.state.web_search = build_web_search(settings, RedisCache(redis), search_client)
        app.state.images = WikipediaImages(search_client, RedisCache(redis))
        app.state.ddg_images = DuckDuckGoImages(RedisCache(redis))
        geo_cache = RedisCache(redis)
        geo_clients = [ExternalApiClient("open-meteo-geocoding", user_agent=settings.nominatim_user_agent,
                                         timeout_seconds=8, max_retries=0),
                       ExternalApiClient("nominatim", user_agent=settings.nominatim_user_agent, timeout_seconds=8,
                                         max_retries=0, min_interval_seconds=1.1)]
        app.state.geocoder = ChainedGeocoder([OpenMeteoGeocoder(geo_clients[0], geo_cache),
                                              NominatimGeocoder(geo_clients[1], geo_cache)])
        logger.info("app_started", environment=settings.environment, version=__version__)
        prewarm = asyncio.create_task(_prewarm_ideas(app)) if settings.environment != "test" else None
        try:
            yield
        finally:
            if prewarm is not None:
                prewarm.cancel()
            await get_tracing().flush()
            await app.state.queue.aclose()
            await search_client.aclose()
            if pay_client is not None:
                await pay_client.aclose()
            for geo_client in geo_clients:
                await geo_client.aclose()
            await redis.aclose()
            await engine.dispose()
            logger.info("app_stopped")

    app = FastAPI(
        title="TravelMate AI API",
        version=__version__,
        lifespan=lifespan,
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/openapi.json",
    )
    app.state.settings = settings

    # Innermost: rejects oversized bodies; the middlewares below still add request-id and security headers to its 413.
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_body_bytes)
    # Last added = outermost. CORS wraps everything so even error responses carry CORS headers.
    app.add_middleware(SecurityHeadersMiddleware, enable_hsts=settings.is_production)
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        expose_headers=["X-Request-ID"],
        max_age=600,
    )

    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(admin.router)
    app.include_router(trips.router)
    app.include_router(runs.router)
    app.include_router(experiences.router)
    app.include_router(payments.router)
    app.include_router(india.router)
    app.include_router(assistant.router)
    app.include_router(destinations.router)
    return app
