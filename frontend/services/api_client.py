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
    currency: str = "USD"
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


class ApiClient:
    def __init__(self, base_url: str, timeout: float = 5.0, transport: httpx.BaseTransport | None = None,
                 token: str | None = None) -> None:
        self._client = httpx.Client(base_url=base_url, timeout=timeout, transport=transport)
        self._token = token

    # ------------------------------------------------------------------ plumbing
    def _request(self, method: str, path: str, *, json: Any = None, params: dict[str, Any] | None = None,
                 expect: tuple[int, ...] = (200,)) -> httpx.Response:
        headers = {"Authorization": f"Bearer {self._token}"} if self._token else {}
        try:
            response = self._client.request(method, path, json=json, params=params, headers=headers)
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
