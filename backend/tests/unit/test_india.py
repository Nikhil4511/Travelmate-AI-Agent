import pytest

from app.core.exceptions import ProviderError
from app.services.geocoding.base import GeoLocation
from app.services.india import check_places, is_indian, known_verdict, suggest_for


class _Geo:
    name = "fake"

    def __init__(self, code: str | None, fail: bool = False) -> None:
        self.code, self.fail = code, fail

    async def geocode(self, name: str) -> GeoLocation | None:
        if self.fail:
            raise ProviderError("down")
        return GeoLocation(query=name, display_name=name, latitude=1, longitude=1, country_code=self.code,
                           provider="fake")


@pytest.mark.parametrize("place,expected", [("Goa", True), ("Kanpur, Uttar Pradesh", True), ("Etawah, India", True),
                                            ("Paris", False), ("Bali, Indonesia", False), ("Zzyzx", None)])
def test_known_verdict(place: str, expected: bool | None) -> None:
    assert known_verdict(place) is expected


async def test_unknown_place_uses_geocoder_country() -> None:
    assert await is_indian("Zzyzx", _Geo("IN")) is True
    assert await is_indian("Zzyzx", _Geo("FR")) is False
    assert await is_indian("Zzyzx", _Geo("in")) is True


async def test_unsure_and_failing_geocoder_allows() -> None:
    assert await is_indian("Zzyzx", None) is True
    assert await is_indian("Zzyzx", _Geo(None, fail=True)) is True


async def test_verdict_for_foreign_destination_has_message_and_suggestions() -> None:
    v = await check_places(None, destination="Switzerland", origin="Delhi")
    assert not v.ok and v.outside == ["Switzerland"]
    assert v.message.startswith("I plan trips in India only.")
    assert {s.name for s in v.suggestions} >= {"Kashmir", "Manali"}


async def test_indian_trip_passes() -> None:
    assert (await check_places(None, destination="Goa", origin="Kanpur")).ok


def test_suggestions_default() -> None:
    assert suggest_for("Atlantis")[0].name == "Goa"
