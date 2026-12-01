"""Import every model so Base.metadata is complete (Alembic and tests rely on this)."""

from app.models.base import Base
from app.models.chat import AgentExecutionLog, Conversation, Message, UserFeedback
from app.models.experiences import TravelExperience
from app.models.payments import Payment
from app.models.travel import (
    Destination,
    FlightOptionRow,
    HotelOptionRow,
    Itinerary,
    ItineraryActivity,
    ItineraryDay,
    PlanningRun,
    Restaurant,
    SavedPlace,
    TravelExpense,
    Trip,
)
from app.models.user import AuthSession, PasswordResetToken, User, UserPreference

__all__ = [
    "TravelExperience", "Payment",
    "AgentExecutionLog", "AuthSession", "Base", "Conversation", "Destination", "FlightOptionRow",
    "HotelOptionRow", "Itinerary", "ItineraryActivity", "ItineraryDay", "Message", "PasswordResetToken",
    "PlanningRun", "Restaurant", "SavedPlace", "TravelExpense", "Trip", "User", "UserFeedback", "UserPreference",
]
