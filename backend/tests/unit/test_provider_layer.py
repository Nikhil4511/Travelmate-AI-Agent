from datetime import date

import pytest
from pydantic import ValidationError

from app.core.exceptions import ConfigError
from app.schemas.provider import DEMO_DISCLAIMER, Provenance, ProviderResult, ResultStatus
from app.schemas.travel import FlightOption, FlightQuery, HotelOption, HotelQuery
from app.services.flights.base import FlightProvider
from app.services.flights.demo import DemoFlightProvider
from app.services.hotels.base import HotelProvider
from app.services.hotels.demo import DemoHotelProvider
from app.services.registry import get_flight_provider, get_hotel_provider
from tests.conftest import make_settings

FQ = FlightQuery(origin="DEL", destination="LIS", depart_date=date(2027, 3, 1), adults=2)
HQ = HotelQuery(destination="Lisbon", check_in=date(2027, 3, 1), check_out=date(2027, 3, 5))


async def test_demo_flights_are_labelled_and_never_look_live_or_bookable():
    result = await DemoFlightProvider().search(FQ)
    assert result.provenance is Provenance.DEMO and result.is_live is False
    assert result.disclaimer == DEMO_DISCLAIMER
    assert len(result.items) == 3
    for item in result.items:
        assert item.provenance is Provenance.DEMO
        assert item.booking_url is None            # never fabricate links
        assert "sample" in item.airline.lower()    # name itself says it is fictional
        assert item.arrival_at > item.departure_at


async def test_demo_hotels_never_invent_ratings_or_links():
    result = await DemoHotelProvider().search(HQ)
    assert result.provenance is Provenance.DEMO and result.disclaimer
    assert all(h.rating is None and h.booking_url is None and "sample" in h.name.lower() for h in result.items)


async def test_demo_data_is_deterministic():
    a, b = await DemoFlightProvider().search(FQ), await DemoFlightProvider().search(FQ)
    assert [i.price for i in a.items] == [i.price for i in b.items]


def test_demo_result_without_disclaimer_is_rejected():
    with pytest.raises(ValidationError, match="disclaimer"):
        ProviderResult[FlightOption](status=ResultStatus.OK, provider="demo", provenance=Provenance.DEMO)


def test_failed_result_requires_error():
    with pytest.raises(ValidationError, match="error"):
        ProviderResult[HotelOption](status=ResultStatus.FAILED, provider="x", provenance=Provenance.LIVE)


async def test_item_provenance_must_match_result_provenance():
    demo_item = (await DemoFlightProvider().search(FQ)).items[0]
    with pytest.raises(ValidationError, match="provenance"):
        ProviderResult[FlightOption](
            status=ResultStatus.OK, provider="x", provenance=Provenance.LIVE, items=[demo_item]
        )


def test_query_validation():
    with pytest.raises(ValidationError):
        FlightQuery(origin="DEL", destination="LIS", depart_date=date(2027, 3, 5), return_date=date(2027, 3, 1))
    with pytest.raises(ValidationError):
        HotelQuery(destination="Lisbon", check_in=date(2027, 3, 5), check_out=date(2027, 3, 5))
    with pytest.raises(ValidationError):
        FlightQuery(origin="DEL", destination="LIS", depart_date=date(2027, 3, 1), currency="usd")


def test_demo_providers_satisfy_the_contracts():
    assert isinstance(DemoFlightProvider(), FlightProvider)
    assert isinstance(DemoHotelProvider(), HotelProvider)


def test_registry_returns_demo_and_refuses_to_fall_back_silently():
    assert isinstance(get_flight_provider(make_settings()), DemoFlightProvider)
    assert isinstance(get_hotel_provider(make_settings()), DemoHotelProvider)
    amadeus = make_settings(flights_provider="amadeus", amadeus_client_id="id", amadeus_client_secret="s")
    with pytest.raises(ConfigError, match="not implemented"):
        get_flight_provider(amadeus)  # configured-but-missing must fail loudly, never serve demo data


def test_adk_service_mode_requires_url():
    from app.core.config import validate_settings
    validate_settings(make_settings())  # default in_process needs nothing
    with pytest.raises(ConfigError, match="ADK_SERVICE_URL"):
        validate_settings(make_settings(adk_mode="service"))
    validate_settings(make_settings(adk_mode="service", adk_service_url="http://adk:8100"))
