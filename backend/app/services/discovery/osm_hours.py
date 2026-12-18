"""Conservative reader for the OpenStreetMap `opening_hours` tag.

A Place can only express ONE daily window, so only schedules that are identical every day are converted:
  "09:00-18:00", "Mo-Su 09:00-18:00", "24/7".
Everything else (weekday-specific hours, several windows, overnight hours, "sunrise-sunset", public-holiday rules)
returns None = unknown. Unknown is shown as unknown and never guessed, so a closed day is never scheduled by mistake.
"""

from __future__ import annotations

import re

_WINDOW = re.compile(r"^(?:mo-su\s+)?([01]?\d|2[0-3]):([0-5]\d)\s*-\s*([01]?\d|2[0-3]):([0-5]\d)$", re.IGNORECASE)


def parse_opening_hours(raw: str | None) -> tuple[str, str] | None:
    if not raw:
        return None
    text = raw.strip()
    if text.lower() == "24/7":
        return "00:00", "23:59"
    match = _WINDOW.match(text)
    if match is None:
        return None
    oh, om, ch, cm = match.groups()
    opens, closes = f"{int(oh):02d}:{om}", f"{int(ch):02d}:{cm}"
    return (opens, closes) if closes > opens else None       # overnight or zero-length windows are unknown
