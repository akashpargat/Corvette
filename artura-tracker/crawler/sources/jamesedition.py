"""JamesEdition - luxury marketplace, strong exotic-dealer coverage."""
import re

from ..models import STATE_NAMES, US_STATES
from .base import Ctx, crawl_simple
NAME, LABEL, KIND = "jamesedition", "JamesEdition", "marketplace"
URLS = ["https://www.jamesedition.com/cars/{make_slug}/{model_slug}?country=United%20States", "https://www.jamesedition.com/cars/{make_slug}/{model_slug}?country=Canada"]

CA_PROVINCES = {"on", "qc", "bc", "ab", "mb", "sk", "ns", "nb", "nl", "pe", "yt", "nt", "nu",
                "ontario", "quebec", "québec", "british columbia", "alberta", "manitoba", "saskatchewan",
                "nova scotia", "new brunswick", "newfoundland and labrador", "prince edward island"}
NORTH_AMERICA = ({"united states", "usa", "us", "canada"} | set(STATE_NAMES) | {s.lower() for s in US_STATES}
                 | CA_PROVINCES)


def card_location(description: str) -> str | None:
    """The card's "City, Country" line: price, then title ("2022 McLaren Artura" or just "McLaren Artura"),
    then location."""
    parts = [p.strip() for p in (description or "").split("|")]
    for i, p in enumerate(parts):
        if re.match(r"\$[\d,]+$", p) and i + 2 < len(parts):
            return parts[i + 2]
    for i, p in enumerate(parts[:-1]):
        if re.match(r"(19|20)\d{2}\s", p):
            return parts[i + 1]
    return None


def outside_north_america(description: str) -> bool:
    """True only for a card that plainly says it is elsewhere ("Blackburn, United Kingdom",
    "Hamburg, Germany"); a card whose location cannot be read is kept."""
    loc = card_location(description)
    if not loc or "," not in loc:
        return False
    place = re.sub(r"\s*\d{5}(-\d{4})?$", "", loc.rsplit(",", 1)[1].strip().lower())   # "fl 33403" -> "fl"
    return place not in NORTH_AMERICA


def fetch(client, ctx: Ctx):
    # JamesEdition ignores the country filter often enough that we trust each card's own location instead:
    # a UK Artura priced in pounds and shown in dollars ranked as a US car and "dropped" with the exchange rate
    out = crawl_simple(client, ctx, name=NAME, label=LABEL, urls=[ctx.url(u) for u in URLS], href_re=r"/cars/{make_slug}/{model_slug}/".format(**ctx.target))
    out = [l for l in out if not outside_north_america((l.extra or {}).get("description", ""))]
    for l in out:
        text = f"{l.location or ''} {(l.extra or {}).get('description', '')}"
        if "canada" in text.lower() and not l.price_local:
            l.country, l.currency = "CA", "CAD"
            l.finalize()
    return out
