"""ECDC public health events: the outbreak entries the European Centre for Disease Prevention and Control lists from
its epidemic intelligence, read from its public listing page (no key, no API).

    https://www.ecdc.europa.eu/en/public-health-events?f[0]=type:outbreaks&f[1]=status:0&f[2]=status:1
    (active and not active, 50 a page, newest first; the page's default view lists active events only)

ECDC updates the listing daily. Each entry is one update of an event: its type (Outbreaks), status (Active or Not
active), title, date and link, under an event id such as 2026-eip-00043, which stays the same across the event's
updates. Relief groups the updates by event and keeps, per event: the id, ECDC's latest title, the disease and place
read from it, the countries in the place, the status, the latest and first update dates and the number of updates
in the read, and the link to the latest update.

ECDC's own content is CC BY 4.0 (its intellectual property notice), but its pages also carry third-party content, so
Relief keeps no entry text: the short summary under each title is never read into a record or published.
"""
from __future__ import annotations

import html
import re
from datetime import date, timedelta

from . import places

BASE = "https://www.ecdc.europa.eu"
LIST_URL = (BASE + "/en/public-health-events?f%5B0%5D=type%3Aoutbreaks&f%5B1%5D=status%3A0&f%5B2%5D=status%3A1"
            "&items_per_page=50"
            "&sort_bef_combine=publication_date_DESC&page={page}")
PER_PAGE = 50
MAX_PAGES = 30         # 625 outbreak updates in Dec 2026; the read stops once a page reaches past PUBLISH_DAYS
OUTBREAKS = "Outbreaks"  # ECDC's type label; entries of other types (Periodic monitoring) are left out
PUBLISH_DAYS = 365     # an event is published when its latest update is this recent
MIN_ENTRIES = 20       # a read with fewer entries (of any type) is a changed page, not a quiet month
LICENCE_URL = "https://creativecommons.org/licenses/by/4.0/"
NOTICE_URL = BASE + "/en/ecdc-intellectual-property-notices"

CARD = re.compile(r'<div[^>]*class="ecdc-card[ "][^>]*>(.*?)(?=<div[^>]*class="ecdc-card[ "]|<nav|</main>|$)', re.S)
LINK = re.compile(r'<a href="(/en/public-health-events/(\d{4}-[a-z]{2,5}-\d{5})/(\d{4}-\d{2}-\d{2}))"[^>]*>(.*?)</a>',
                  re.S)
BADGE = re.compile(r'<span[^>]*class="[^"]*\bbadge\b[^"]*"[^>]*>([^<]*)</span>')
TIME = re.compile(r'<time datetime="([^"]+)"')
TOTAL = re.compile(r"(\d[\d,]*)\s+results")
YEAR_TAIL = re.compile(r"[\s,]*(?:[-–—]\s*)?\b(19|20)\d{2}(?:\s*[-–/]\s*(19|20)?\d{2})?\s*$")
STATUSES = ("Active", "Not active")
# ECDC's own place forms that name no country (its spelling "multicounty" included).
DISEASE_PLACE_NAMES = re.compile(r"(?i)\b(sudan virus|middle east respiratory|west nile|rift valley|"
                                 r"japanese encephalitis|crimean-congo)\b")
REGION_FORMS = {"multi country": "Multi-country", "eu eea": "EU/EEA", "eu/eea": "EU/EEA", "multicounty": "Multi-country"}


def _text(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def parse_page(body: bytes) -> tuple[list[dict], int | None]:
    """(entries, total results ECDC states) from one listing page. An entry: event id, update day, title, type,
    status (None when the entry shows none: ECDC badges active entries only), time, link. The summary under the
    title is not read."""
    t = body.decode("utf-8", errors="replace")
    if "public-health-events" not in t:
        raise ValueError("ECDC listing page has no public-health-events links")
    total = TOTAL.search(t)
    out, seen = [], set()
    for m in CARD.finditer(t):
        card = m.group(1)
        lk = LINK.search(card)
        if not lk:
            continue
        path, event_id, day, title = lk.group(1), lk.group(2), lk.group(3), _text(lk.group(4))
        if path in seen:
            continue
        seen.add(path)
        badges = [_text(b) for b in BADGE.findall(card)]
        tm = TIME.search(card)
        out.append({"event_id": event_id, "update_day": day, "title": title,
                    "event_type": next((b for b in badges if b not in STATUSES), None),
                    "status": next((b for b in badges if b in STATUSES), None),
                    "published_at": tm.group(1) if tm else None,
                    "url": BASE + path})
    return out, int(total.group(1).replace(",", "")) if total else None


def split(title: str) -> tuple[str, str | None]:
    """(disease, place) from an ECDC title: "<disease> – <place> – <year>", the year dropped from the place."""
    disease, place = places.split_title(title)
    if place:
        place = YEAR_TAIL.sub("", place).strip(" ,–-") or None
    return disease, place


def record(updates: list[dict], complete: bool) -> dict:
    """One event from its updates (any order). `complete`: the read reached ECDC's oldest entry, so the first update
    read is the event's first on the listing."""
    ups = sorted(updates, key=lambda u: (u["update_day"], u["url"]), reverse=True)
    last = ups[0]
    disease, place = split(last["title"])
    ccs, regions, rest = places.countries_in(place or "")
    if place and not (ccs or regions) and rest.lower() in REGION_FORMS:
        regions, rest = [REGION_FORMS[rest.lower()]], ""
    if not (ccs or regions):
        # Many ECDC titles have no dash before the place ("Measles outbreak in Latvia 2026"): read the whole title,
        # with the disease names that contain a country's name taken out first.
        whole = DISEASE_PLACE_NAMES.sub(" ", last["title"])
        ccs, regions, _ = places.countries_in(whole)
        if ccs or regions:
            rest = ""
    return {
        "key": f"ecdc:{last['event_id']}",
        "lane": "ecdc",
        "event_id": last["event_id"],
        "title": last["title"],
        "disease": disease,
        "place": place,
        "countries": ccs,
        "regions": regions,
        "place_parsed": (not place) or bool(ccs or regions),
        "place_unread": rest if place and not (ccs or regions) else None,
        "status": last["status"],
        "event_type": last["event_type"],
        "latest_update_day": last["update_day"],
        "first_update_day": ups[-1]["update_day"],
        "first_update_complete": complete,
        "updates": len(ups),
        "url": last["url"],
    }


def build(entries: list[dict], today: date, complete: bool) -> tuple[list[dict], dict]:
    by: dict[str, list[dict]] = {}
    for e in entries:
        by.setdefault(e["event_id"], []).append(e)
    cutoff = (today - timedelta(days=PUBLISH_DAYS)).isoformat()
    recs = [record(u, complete) for u in by.values()]
    out = [r for r in recs if r["latest_update_day"] >= cutoff]
    out.sort(key=_newest, reverse=True)
    extra = {"entries_read": len(entries), "events_read": len(recs),
             "oldest_read": min((e["update_day"] for e in entries), default=None), "read_complete": complete,
             **_counts(out)}
    return out, extra


def _newest(r: dict) -> tuple[str, str]:
    return r["latest_update_day"], r["key"]


def _counts(out: list[dict]) -> dict:
    parsed = [r for r in out if r["place"]]
    return {"published": len(out), "active": sum(1 for r in out if r["status"] == "Active"),
            "places_parsed": sum(1 for r in parsed if r["place_parsed"]), "places_stated": len(parsed),
            "unread_places": [r["place"] for r in parsed if not r["place_parsed"]]}


def overlay(kept: list[dict], entries: list[dict], today: date) -> tuple[list[dict], dict]:
    """(records, counts): the events of the last full read, with the newer updates of a short read laid over them.

    A short read lists active events only, so an event missing from it has not ended. An event keeps its status from
    the last full read until a newer update of it is read, and leaves when its latest update passes PUBLISH_DAYS."""
    by: dict[str, list[dict]] = {}
    for e in entries:
        by.setdefault(e["event_id"], []).append(e)
    out = {r["event_id"]: r for r in kept}
    for event_id, updates in by.items():
        old = out.get(event_id)
        new = [u for u in updates if old is None or u["update_day"] > old["latest_update_day"]]
        if not new:
            continue
        r = record(new, False)
        if old:
            r.update(first_update_day=old["first_update_day"], first_update_complete=old["first_update_complete"],
                     updates=old["updates"] + r["updates"])
        out[event_id] = r
    cutoff = (today - timedelta(days=PUBLISH_DAYS)).isoformat()
    recs = sorted((r for r in out.values() if r["latest_update_day"] >= cutoff), key=_newest, reverse=True)
    return recs, _counts(recs)


def _day(d: str | None) -> str:
    if not d:
        return "an unknown date"
    x = date.fromisoformat(d[:10])
    return f"{x.day} {x:%b %Y}"


def coverage(extra: dict) -> str:
    """What the published list covers, in words, for the page and the feed's health record."""
    if extra.get("list") == "full":
        return "every outbreak ECDC has updated in the last 12 months"
    short = f"active events only, back to {_day(extra.get('oldest_read'))}"
    if extra.get("list") == "kept":
        return (f"the full 12-month list as read on {_day(extra.get('full_read_at'))}, with newer updates from a "
                f"shorter reading ({short})")
    return short
