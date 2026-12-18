"""HTTP client for the FastAPI backend.

The Streamlit *server* calls the API (backend-for-frontend pattern), so the session token lives only in server-side
session state and never reaches the browser. The token is sent as `Authorization: Bearer ...` and never logged.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError


class ApiUnavailable(Exception):
    """The backend could not be reached or returned an unusable response."""


class ApiError(Exception):
    """The backend answered with an error. `message` is safe to show to the user."""

    def __init__(self, status: int, code: str, message: str, fields: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.status, self.code, self.message, self.fields = status, code, message, fields or {}

    @property
    def unauthenticated(self) -> bool:
        return self.status == 401


class ComponentStatus(BaseModel):
    ok: bool
    latency_ms: float
    detail: str | None = None


class ReadyStatus(BaseModel):
    status: Literal["ready", "degraded"]
    components: dict[str, ComponentStatus]


class User(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    email: str
    display_name: str | None = None
    role: str = "user"

    @property
    def name(self) -> str:
        return self.display_name or self.email.split("@")[0]


class SessionInfo(BaseModel):
    model_config = ConfigDict(extra="ignore")

    session_token: str = Field(repr=False)
    user: User


class Trip(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    title: str
    destination_name: str
    origin: str | None = None
    start_date: date
    end_date: date
    adults: int = 1
    children: int = 0
    budget_total: Decimal | None = None
    currency: str = "INR"
    preferences: dict[str, Any] = Field(default_factory=dict)
    status: str = "draft"
    created_at: datetime | None = None
    updated_at: datetime | None = None

    @property
    def nights(self) -> int:
        return (self.end_date - self.start_date).days

    @property
    def travelers(self) -> int:
        return self.adults + self.children


class TripPage(BaseModel):
    items: list[Trip]
    total: int


def _validation_fields(body: dict[str, Any]) -> dict[str, str]:
    fields: dict[str, str] = {}
    for issue in body.get("issues", []) or []:
        loc = [str(p) for p in issue.get("loc", []) if p not in ("body", "query")]
        if loc:
            fields[".".join(loc)] = str(issue.get("msg", "invalid"))
    return fields


class Run(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    trip_id: str
    status: str
    plan_status: str | None = None
    questions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    reason: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @property
    def active(self) -> bool:
        return self.status in ("queued", "running")


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    role: str
    content: str


CHAT_TIMEOUT = 60.0


class PaymentConfig(BaseModel):
    model_config = ConfigDict(extra="ignore")

    enabled: bool = False
    provider: str = "demo"
    mode: str = "none"
    max_amount_inr: int = 500000


class Payment(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reference: str
    amount_inr: float
    currency: str = "INR"
    description: str = ""
    status: str = "created"
    mode: str = "test"
    pay_url: str | None = None
    created_at: datetime | None = None
    paid_at: datetime | None = None


class Experience(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    destination: str
    title: str
    body: str
    rating: int
    visited_on: str | None = None
    author: str = "Traveller"
    created_at: datetime | None = None
    mine: bool = False


class WebHit(BaseModel):
    model_config = ConfigDict(extra="ignore")

    title: str
    url: str
    snippet: str = ""
    provider: str = ""


class ResearchTopic(BaseModel):
    model_config = ConfigDict(extra="ignore")

    topic: str
    hits: list[WebHit] = []


class Research(BaseModel):
    model_config = ConfigDict(extra="ignore")

    destination: str = ""
    topics: list[ResearchTopic] = []
    note: str = ""


class Suggestion(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    why: str = ""


class IndiaCheck(BaseModel):
    model_config = ConfigDict(extra="ignore")

    ok: bool
    message: str = ""
    suggestions: list[Suggestion] = []


class AssistantReply(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reply: str
    suggestions: list[Suggestion] = []
    trip_id: str | None = None
    run_id: str | None = None


class PlaceImage(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str
    image_url: str
    page_url: str
    caption: str = ""
    credit: str = ""
    fallback_url: str = ""


class Destination(BaseModel):
    model_config = ConfigDict(extra="ignore")

    slug: str
    name: str
    state: str
    categories: list[str] = []
    tagline: str = ""
    blurb: str = ""
    best_time: str = ""
    highlights: list[str] = []
    start_from: str = ""
    image: PlaceImage | None = None


class ApiClient:
    def __init__(self, base_url: str, timeout: float = 5.0, transport: httpx.BaseTransport | None = None,
                 token: str | None = None) -> None:
        self._client = httpx.Client(base_url=base_url, timeout=timeout, transport=transport)
        self._token = token

    # ------------------------------------------------------------------ plumbing
    def _request(self, method: str, path: str, *, json: Any = None, params: dict[str, Any] | None = None,
                 expect: tuple[int, ...] = (200,), timeout: float | None = None) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._token}"} if self._token else {}
        try:
            response = self._client.request(method, path, json=json, params=params, headers=headers,
                                            **({"timeout": timeout} if timeout else {}))
        except httpx.HTTPError as exc:
            raise ApiUnavailable(f"Cannot reach the API ({type(exc).__name__}).") from exc
        if response.status_code in expect:
            return response
        try:
            body = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        if response.status_code >= 500:
            raise ApiUnavailable("The service had a problem. Please try again in a moment.")
        message = str(body.get("message") or "The request could not be completed.")
        raise ApiError(response.status_code, str(body.get("error_code") or "error"), message, _validation_fields(body))

    @staticmethod
    def _parse[T: BaseModel](model: type[T], response: httpx.Response) -> T:
        try:
            return model.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise ApiUnavailable("The API returned an unreadable response.") from exc

    # ------------------------------------------------------------------ health
    def ready(self) -> ReadyStatus:
        """Fetch /health/ready. A 503 still carries a valid body describing what is down."""
        try:
            response = self._client.get("/health/ready")
        except httpx.HTTPError as exc:
            raise ApiUnavailable(f"Cannot reach the API ({type(exc).__name__}).") from exc
        if response.status_code not in (200, 503):
            raise ApiUnavailable(f"The API returned an unexpected status ({response.status_code}).")
        try:
            return ReadyStatus.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            raise ApiUnavailable("The API returned an unreadable response.") from exc

    # ------------------------------------------------------------------ auth
    def register(self, email: str, password: str, display_name: str | None) -> User:
        body = {"email": email, "password": password, "display_name": display_name or None}
        return self._parse(User, self._request("POST", "/auth/register", json=body, expect=(201,)))

    def login(self, email: str, password: str) -> SessionInfo:
        body = {"email": email, "password": password}
        return self._parse(SessionInfo, self._request("POST", "/auth/login", json=body))

    def logout(self) -> None:
        self._request("POST", "/auth/logout", expect=(204,))

    def logout_everywhere(self) -> None:
        self._request("POST", "/auth/logout-all", expect=(204,))

    def me(self) -> User:
        return self._parse(User, self._request("GET", "/auth/me"))

    def change_password(self, current: str, new: str) -> None:
        self._request("POST", "/auth/password/change", json={"current_password": current, "new_password": new})

    def forgot_password(self, email: str) -> None:
        self._request("POST", "/auth/password/forgot", json={"email": email}, expect=(202,))

    def reset_password(self, token: str, new_password: str) -> None:
        self._request("POST", "/auth/password/reset", json={"token": token, "new_password": new_password})

    # ------------------------------------------------------------------ trips
    def list_trips(self, limit: int = 50, offset: int = 0) -> TripPage:
        return self._parse(TripPage, self._request("GET", "/trips", params={"limit": limit, "offset": offset}))

    def create_trip(self, fields: dict[str, Any]) -> Trip:
        return self._parse(Trip, self._request("POST", "/trips", json=fields, expect=(201,)))

    def get_trip(self, trip_id: str) -> Trip:
        return self._parse(Trip, self._request("GET", f"/trips/{trip_id}"))

    def update_trip(self, trip_id: str, fields: dict[str, Any]) -> Trip:
        return self._parse(Trip, self._request("PATCH", f"/trips/{trip_id}", json=fields))

    def delete_trip(self, trip_id: str) -> None:
        self._request("DELETE", f"/trips/{trip_id}", expect=(204,))

    def duplicate_trip(self, trip_id: str) -> Trip:
        return self._parse(Trip, self._request("POST", f"/trips/{trip_id}/duplicate", expect=(201,)))

    # ------------------------------------------------------------------ admin
    def admin_stats(self) -> dict[str, int]:
        data = self._request("GET", "/admin/stats").json()
        return {str(k): int(v) for k, v in data.items()}

    def close(self) -> None:
        self._client.close()

    # ------------------------------------------------------------------ planning runs and chat
    def start_run(self, trip_id: str) -> Run:
        return self._parse(Run, self._request("POST", f"/trips/{trip_id}/runs", expect=(202,)))

    def latest_run(self, trip_id: str) -> Run | None:
        try:
            return self._parse(Run, self._request("GET", f"/trips/{trip_id}/runs/latest"))
        except ApiError as exc:
            if exc.status == 404:
                return None
            raise

    def get_run(self, run_id: str) -> Run:
        return self._parse(Run, self._request("GET", f"/runs/{run_id}"))

    def answer_run(self, run_id: str, answer: str) -> Run:
        return self._parse(Run, self._request("POST", f"/runs/{run_id}/answer", json={"answer": answer},
                                              expect=(202,)))

    def trip_plan(self, trip_id: str) -> dict[str, Any] | None:
        """The latest completed plan, or None if the trip has not been planned yet."""
        try:
            body = self._request("GET", f"/trips/{trip_id}/plan").json()
        except ApiError as exc:
            if exc.status == 404:
                return None
            raise
        plan = body.get("plan") if isinstance(body, dict) else None
        if not isinstance(plan, dict):
            raise ApiUnavailable("The API returned an unreadable plan.")
        return plan

    def chat_history(self, trip_id: str) -> list[ChatMessage]:
        rows = self._request("GET", f"/trips/{trip_id}/chat").json()
        try:
            return [ChatMessage.model_validate(r) for r in rows]
        except (ValidationError, TypeError) as exc:
            raise ApiUnavailable("The API returned an unreadable response.") from exc

    def chat_send(self, trip_id: str, message: str) -> ChatMessage:
        body = self._request("POST", f"/trips/{trip_id}/chat", json={"message": message}, timeout=CHAT_TIMEOUT).json()
        try:
            return ChatMessage.model_validate(body["assistant"])
        except (ValidationError, KeyError, TypeError) as exc:
            raise ApiUnavailable("The API returned an unreadable response.") from exc

    # ------------------------------------------------------------------ community and research
    def _rows[T: BaseModel](self, model: type[T], response: httpx.Response) -> list[T]:
        try:
            return [model.model_validate(r) for r in response.json()]
        except (ValidationError, TypeError, ValueError) as exc:
            raise ApiUnavailable("The API returned an unreadable response.") from exc

    def list_experiences(self, destination: str) -> list[Experience]:
        return self._rows(Experience, self._request("GET", "/experiences", params={"destination": destination}))

    def my_experiences(self) -> list[Experience]:
        return self._rows(Experience, self._request("GET", "/experiences/mine"))

    def payment_config(self) -> PaymentConfig:
        return self._parse(PaymentConfig, self._request("GET", "/payments/config"))

    def create_payment(self, amount_inr: int, description: str, trip_id: str | None = None) -> Payment:
        body: dict[str, Any] = {"amount_inr": amount_inr, "description": description}
        if trip_id:
            body["trip_id"] = trip_id
        return self._parse(Payment, self._request("POST", "/payments/links", json=body, expect=(201,)))

    def refresh_payment(self, reference: str) -> Payment:
        return self._parse(Payment, self._request("POST", f"/payments/{reference}/refresh"))

    def my_payments(self) -> list[Payment]:
        return self._rows(Payment, self._request("GET", "/payments"))

    def post_experience(self, fields: dict[str, Any]) -> Experience:
        return self._parse(Experience, self._request("POST", "/experiences", json=fields, expect=(201,)))

    def delete_experience(self, experience_id: str) -> None:
        self._request("DELETE", f"/experiences/{experience_id}", expect=(204,))

    def local_research(self, destination: str) -> Research:
        return self._parse(Research, self._request("GET", "/research/local", params={"destination": destination},
                                                   timeout=CHAT_TIMEOUT))

    def india_check(self, destination: str, origin: str = "") -> IndiaCheck:
        return self._parse(IndiaCheck, self._request("GET", "/india/check",
                                                     params={"destination": destination, "origin": origin}))

    def destinations(self) -> list[Destination]:
        return self._rows(Destination, self._request("GET", "/destinations", timeout=CHAT_TIMEOUT))

    def destination_pictures(self, slug: str) -> list[PlaceImage]:
        return self._rows(PlaceImage, self._request("GET", "/destinations/pictures", params={"slug": slug},
                                                    timeout=CHAT_TIMEOUT))

    def destination_image(self, name: str, timeout: float = 4.0, near: str = "", hint: str = "") -> PlaceImage | None:
        params = {"name": name, **({"near": near} if near else {}), **({"hint": hint} if hint else {})}
        data = self._request("GET", "/research/destination-image", params=params, timeout=timeout).json()
        return PlaceImage.model_validate(data) if data else None

    def assistant(self, message: str) -> AssistantReply:
        return self._parse(AssistantReply, self._request("POST", "/assistant", json={"message": message},
                                                         timeout=CHAT_TIMEOUT))

    def place_images(self, names: list[str]) -> list[PlaceImage]:
        return self._rows(PlaceImage, self._request("GET", "/research/images", params={"name": names[:6]},
                                                    timeout=CHAT_TIMEOUT))
