"""Editorial catalogue of Indian destinations for the home page (original text, written for this project).

Each entry has a Wikipedia article title used to find a picture, and a DuckDuckGo query as the fallback."""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

from pydantic import BaseModel

from app.services.images.ddg import DuckDuckGoImages
from app.services.images.wikipedia import PlaceImage, WikipediaImages

CATEGORIES = ["Beaches", "Heritage", "Mountains", "Romantic", "Spiritual", "Nature", "Adventure"]


@dataclass(frozen=True)
class Destination:
    slug: str
    name: str
    state: str
    categories: tuple[str, ...]
    tagline: str
    blurb: str
    best_time: str
    highlights: tuple[str, ...]
    wiki: str
    start_from: str          # the name passed to "Build a trip"


CATALOGUE: tuple[Destination, ...] = (
    Destination("goa", "Goa", "Goa", ("Beaches", "Romantic"), "Sun, sand and slow evenings",
                "Long beaches in the north, quiet coves in the south, and a Portuguese-era old town of painted houses "
                "and churches. Spend mornings on the sand and evenings at the shacks.", "November to February",
                ("Palolem Beach", "Fort Aguada", "Basilica of Bom Jesus"), "Goa", "Goa"),
    Destination("jaipur", "Jaipur", "Rajasthan", ("Heritage",), "The Pink City of forts and bazaars",
                "A walled city of palaces, observatories and crowded markets, with hill forts above it. Go early to "
                "the forts and spend afternoons in the old bazaars.", "October to March",
                ("Amer Fort", "City Palace, Jaipur", "Hawa Mahal"), "Jaipur", "Jaipur"),
    Destination("udaipur", "Udaipur", "Rajasthan", ("Romantic", "Heritage"), "The city of lakes",
                "Palaces reflected in lake water, boat rides at sunset and old havelis along narrow lanes. It is "
                "among the most popular honeymoon cities in India.", "September to March",
                ("Lake Pichola", "City Palace, Udaipur", "Sajjangarh Palace"), "Udaipur", "Udaipur"),
    Destination("kerala", "Kerala", "Kerala", ("Nature", "Romantic"), "Backwaters, tea hills and spice gardens",
                "Drift through the Alleppey backwaters on a houseboat, then climb to the tea estates of Munnar. "
                "Add Kochi's old quarter and a beach at Varkala.", "September to March",
                ("Alappuzha", "Munnar", "Fort Kochi"), "Kerala", "Alleppey"),
    Destination("manali", "Manali", "Himachal Pradesh", ("Mountains", "Adventure"),
                "Snow, pine forests and mountain roads",
                "A Himalayan valley town with cafes, hot springs and day trips to snow. A base for paragliding, "
                "river rafting and the high road towards Ladakh.", "March to June and December to February",
                ("Solang Valley", "Rohtang Pass", "Old Manali"), "Manali", "Manali"),
    Destination("varanasi", "Varanasi", "Uttar Pradesh", ("Spiritual", "Heritage"), "Dawn on the ghats of the Ganga",
                "One of the oldest living cities in the world. Take a boat at sunrise, walk the ghats and watch the "
                "evening aarti. Sarnath, where the Buddha first taught, is nearby.", "October to March",
                ("Dashashwamedh Ghat", "Kashi Vishwanath Temple", "Sarnath"), "Varanasi", "Varanasi"),
    Destination("rishikesh", "Rishikesh", "Uttarakhand", ("Spiritual", "Adventure"), "Yoga, rapids and the Ganga",
                "A riverside town for yoga retreats and white-water rafting in the foothills of the Himalaya. "
                "Cross the suspension bridges and attend the evening aarti at Triveni Ghat.",
                "September to November and February to May",
                ("Laxman Jhula", "Triveni Ghat", "Neelkanth Mahadev Temple"),
                "Rishikesh", "Rishikesh"),
    Destination("andaman", "Andaman Islands", "Andaman and Nicobar Islands", ("Beaches", "Adventure"),
                "Clear water, coral and white sand",
                "An island chain for snorkelling, diving and some of India's best beaches. Base yourself at Port Blair "
                "and take ferries to Havelock and Neil islands.", "October to May",
                ("Radhanagar Beach", "Cellular Jail", "Neil Island"), "Andaman and Nicobar Islands", "Port Blair"),
    Destination("darjeeling", "Darjeeling", "West Bengal", ("Mountains", "Nature"), "Tea gardens and Kanchenjunga",
                "A hill station of tea estates, a toy train and, on a clear morning, views of Kanchenjunga "
                "from Tiger Hill.",
                "March to May and October to December",
                ("Tiger Hill", "Darjeeling Himalayan Railway", "Batasia Loop"), "Darjeeling", "Darjeeling"),
    Destination("ladakh", "Ladakh", "Ladakh", ("Mountains", "Adventure"), "High passes, monasteries and blue lakes",
                "A high-altitude desert of monasteries, mountain passes and lakes. Allow days to acclimatise in Leh "
                "before heading to Nubra Valley and Pangong Lake.", "May to September",
                ("Pangong Tso", "Nubra Valley", "Thiksey Monastery"), "Ladakh", "Leh"),
    Destination("hampi", "Hampi", "Karnataka", ("Heritage", "Nature"), "Ruins among boulders",
                "The remains of the Vijayanagara capital spread across a landscape of boulders and banana fields. "
                "Rent a bicycle and explore temples at your own pace.", "October to February",
                ("Virupaksha Temple", "Vittala Temple", "Matanga Hill"), "Hampi", "Hampi"),
    Destination("pondicherry", "Pondicherry", "Puducherry", ("Romantic", "Beaches"), "French streets by the sea",
                "A seaside town with a French quarter of yellow houses, bakeries and cafes, and Auroville nearby. "
                "A relaxed few days of walking and eating.", "October to March",
                ("White Town, Puducherry", "Promenade Beach", "Auroville"), "Pondicherry", "Pondicherry"),
)
BY_SLUG = {d.slug: d for d in CATALOGUE}


class DestinationOut(BaseModel):
    slug: str
    name: str
    state: str
    categories: list[str]
    tagline: str
    blurb: str
    best_time: str
    highlights: list[str]
    start_from: str
    image: PlaceImage | None = None


def about(image: PlaceImage, near: str) -> bool:
    """True when what the source says about the picture (title, description, page or file address) names `near`."""
    words = [w for w in re.split(r"[\s,]+", near.lower()) if len(w) > 2]
    text = " ".join((image.context, image.caption, image.page_url, image.image_url)).lower()
    return bool(words) and all(w in text for w in words)


async def related_picture(wiki: WikipediaImages, ddg: DuckDuckGoImages | None, title: str, near: str,
                          hint: str = "") -> PlaceImage | None:
    """A picture of `title` that is really about `near` (the trip's destination), or None. Nothing else is shown.

    With a hint (a season, a festival ...) only the web image search is used, since Wikipedia has no such pages.
    """
    if not hint:
        found = await wiki.one(title)
        if found is not None and about(found, near):
            return found
    if ddg is None:
        return None
    parts = [title, "" if near.lower() in title.lower() else near, hint, "India"]
    rows = await ddg.search(title, " ".join(p for p in parts if p), count=6)
    return next((r for r in rows if about(r, near)), None)


async def picture(wiki: WikipediaImages, ddg: DuckDuckGoImages | None, title: str, query: str) -> PlaceImage | None:
    found = await wiki.one(title)
    if found is None and ddg is not None:
        rows = await ddg.search(title, query, count=1)
        found = rows[0] if rows else None
    return found


async def destination_cards(wiki: WikipediaImages, ddg: DuckDuckGoImages | None) -> list[DestinationOut]:
    images = await asyncio.gather(*(picture(wiki, ddg, d.wiki, f"{d.name} {d.state} India travel") for d in CATALOGUE))
    return [DestinationOut(slug=d.slug, name=d.name, state=d.state, categories=list(d.categories), tagline=d.tagline,
                           blurb=d.blurb, best_time=d.best_time, highlights=list(d.highlights),
                           start_from=d.start_from, image=img) for d, img in zip(CATALOGUE, images, strict=True)]


async def warm(wiki: WikipediaImages, ddg: DuckDuckGoImages | None, name: str) -> None:
    """Look a place's picture up ahead of time so it is cached when the traveller opens the page."""
    try:
        await picture(wiki, ddg, name, f"{name} India travel")
    except Exception:  # noqa: BLE001 - warming is best effort
        return
