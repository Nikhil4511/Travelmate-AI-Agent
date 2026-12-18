"""Researched costs: deterministic parsing, median, bounds, honest fallback."""

from datetime import UTC, date, datetime
from decimal import Decimal

from app.agents.budget import run_budget_agent
from app.core.exceptions import ProviderError
from app.schemas.agents import TravelRequest
from app.schemas.provider import Provenance
from app.services.costs import CostFinding, parse_amounts, research_costs
from app.services.currency.base import IdentityConverter
from app.services.websearch.base import WebHit, WebSearchResult


def test_parse_amounts_symbols_codes_ranges_and_thousands():
    assert parse_amounts("Meals cost $10-20 a day") == [(Decimal(15), "USD")]
    assert parse_amounts("about €25 and 1,200 INR or EUR 30") == [
        (Decimal(25), "EUR"), (Decimal(1200), "INR"), (Decimal(30), "EUR")]
    assert parse_amounts("no money here, year 2026") == []


class Web:
    name = "fake"

    def __init__(self, texts: dict[str, list[str]], fail: bool = False) -> None:
        self.texts, self.fail = texts, fail

    async def search(self, query: str, *, max_results: int = 5) -> WebSearchResult:
        if self.fail:
            raise ProviderError()
        key = next(k for k in self.texts if k in query)
        hits = [WebHit(title="t", url=f"https://s{i}.example/p", snippet=s, provider="fake")
                for i, s in enumerate(self.texts[key])]
        return WebSearchResult(query=query, provider="fake", hits=hits, fetched_at=datetime.now(UTC))


async def test_median_of_per_day_figures_with_sources_and_noise_ignored():
    web = Web({
        "food": ["Food is about $20 per day", "Eat for $30 a day", "Budget $40 daily", "A hotel is $900 per day"],
        "transport": ["Taxis cost $8 per day"],                      # only one figure: not enough
        "attraction": ["Entry $10", "Ticket $20", "Admission $30", "Tour $5000"],
    })
    found = await research_costs(web, IdentityConverter(), "Lisbon", "USD")
    assert found["food"].per_person_day == Decimal("30.00") and found["food"].samples == 3
    assert all(u.startswith("https://") for u in found["food"].sources)
    assert found["activities"].per_person_day == Decimal("20.00")      # 5000 is outside the plausible range
    assert "local_transport" not in found


async def test_search_failure_means_no_findings_not_an_error():
    assert await research_costs(Web({}, fail=True), IdentityConverter(), "Lisbon", "USD") == {}


REQ = TravelRequest(destination="Lisbon", origin="Delhi", start_date=date(2027, 3, 1), end_date=date(2027, 3, 4),
                    travelers=2, budget_total=Decimal("2000"), currency="EUR", interests=["food"])


async def test_budget_uses_researched_figures_and_keeps_placeholders_elsewhere():
    found = {"food": CostFinding(Decimal("30.00"), 3, ["https://a.example/x"])}
    res = await run_budget_agent(REQ, flight=None, hotel=None, researched=found)
    by = {line.category: line for line in res.data.lines}
    assert by["food"].amount == Decimal("240.00") and by["food"].sources == ["https://a.example/x"]   # 30*2*4
    assert by["food"].provenance is Provenance.ESTIMATED and "not a quote" in by["food"].basis
    assert "PLACEHOLDER" in by["local_transport"].basis and by["local_transport"].sources == []
    assert sum(line.amount for line in res.data.lines) == res.data.total
