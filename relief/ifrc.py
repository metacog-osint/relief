"""IFRC GO appeals: Emergency Appeals and DREF allocations, as the IFRC publishes them.

Read from the public GO API (goadmin.ifrc.org/api/v2/appeal/, no key). Three reads each run:
  1. every appeal IFRC marks Active (status=0), whatever its start date;
  2. every appeal that started since BASELINE_START, for each country's own record;
  3. every appeal that started before BASELINE_START, used only to date an emergency's first appeal (below).
Published: active appeals, plus any appeal that started in the last RECENT_DAYS. The baseline reads are used for
counts and links only; the records are never republished (GO's terms: non-commercial use, no copying of the data
bank or a substantial part of it; maps, charts and analyses are allowed). history/ keeps an index (id, hash, link)
and counts; the full records go to the private archive only (archive.py).

Amounts are in Swiss francs (CHF), as IFRC states appeals. A DREF allocation is normally funded in full on
approval, so its funded share says little; an Emergency Appeal's funded share is the measure of response.

Regional and global appeals. IFRC codes a country's appeal with a three-letter prefix, the country's two-letter
code and a number (MDRKE075). A code without that country part is a regional or global appeal (MDRS1001,
MGR65002, MDR42005, MDRTIGRAY). GO still gives one country for it, often where the appeal is run from (MGR65002,
the Ukraine and impacted countries appeal, is under Hungary, home of IFRC's Europe Regional Office), so that
country is not the place the appeal serves. Such a record keeps GO's country as given and gains `regional` and
`office` (GO's `sector`, the IFRC office named). It is left out of every country's own appeal count, and the
published record names the emergency's countries as GO's emergency record lists them (`countries`). A failed read
of one emergency record leaves the rest of the lane alone: the record keeps the countries last read for that
emergency, or gets none and `countries_unread`, and the emergency is listed in the lane's `emergencies_unread`.
GO files a few regional appeals under a region ("Africa Region") with no country code: such a record's `country` is None.

Country from the code. GO's country field is now and then wrong or empty on a country appeal (MDRMG024, "Madagascar -
Floods sEAP", is under Mauritius; a few are under GO's placeholder "IFRC", which has no country code). The code's
country part then places the appeal: always when GO gives no country, and when GO gives another one only if IFRC's
name for the appeal names the code's country and not GO's (MDRPS014, the Palestine Red Crescent's response to the
2023 earthquake in Syria, names both and stays in Syria, as GO has it). Such a record gains `country_from_code` and
`recorded_country` (GO's country as given, or None).

Emergencies, not appeals. One emergency often draws more than one appeal (a DREF allocation, then an Emergency
Appeal; an "imminent" allocation, then an Early Action Protocol), and GO ties them to one emergency record.
`place_context` counts each country's emergencies once, at the start of its first appeal; an appeal GO ties to no
emergency counts as its own. An emergency whose first appeal is older than the ten-year window is outside it, however
many appeals follow, so the older appeals are read as well; they are used for that date only.

Anticipatory allocations (made ahead of a forecast or expected hazard: Early Action Protocols, "imminent" DREFs, readiness and preparedness allocations) are read from IFRC's appeal type and name
(`anticipatory`) and counted apart as well, because they were rare in the early years of the ten-year baseline.
"""
from __future__ import annotations

import json
import math
import re
from datetime import date, timedelta

from . import places

API = "https://goadmin.ifrc.org/api/v2/appeal/"
ACTIVE_URL = API + "?status=0&limit=500&ordering=-start_date&format=json"
HISTORY_URL = API + "?start_date__gte={start}&limit=500&ordering=-start_date&format=json"
EARLIER_URL = API + "?start_date__lt={start}&limit=500&ordering=-start_date&format=json"
EVENT_URL = "https://goadmin.ifrc.org/api/v2/event/{id}/?format=json"
COUNTRY_CODE = re.compile(r"^[A-Z]{3}([A-Z]{2})\d")
# Words in IFRC's own name for an appeal that mark an allocation made ahead of a hazard. "EAP" and "sEAP" are IFRC's
# (simplified) Early Action Protocols.
ANTICIPATORY = re.compile(r"(?<![A-Za-z])(?:s?EAPs?|imminent|anticipat\w+|early[ -]action\w*|forecast\w*|readiness"
                          r"|preparedness)(?![A-Za-z])", re.I)
ANTICIPATORY_TYPES = ("Forecast Based Action",)
EMERGENCY_PAGE = "https://go.ifrc.org/emergencies/{id}"
COUNTRY_PAGE = "https://go.ifrc.org/countries/{id}"
REGION_PAGE = "https://go.ifrc.org/regions/{id}"
BASELINE_YEARS = 10
RECENT_DAYS = 90


def baseline_start(today: date) -> date:
    return date(today.year - BASELINE_YEARS, today.month, min(today.day, 28))


def parse_page(body: bytes) -> tuple[list[dict], str | None, int]:
    doc = json.loads(body)
    if not isinstance(doc, dict) or "results" not in doc:
        raise ValueError("GO reply has no results list")
    return doc["results"], doc.get("next"), int(doc.get("count") or 0)


def _day(s: str | None) -> str | None:
    return s[:10] if s else None


def _amount(x) -> float:
    """An amount as GO gives it, as a number. Missing reads as 0, and so does NaN or an infinite value (float()
    takes "NaN", "Infinity" and 1e999), which is no amount at all and which JSON cannot carry."""
    v = float(x or 0)
    return v if math.isfinite(v) else 0.0


def is_regional(code: str | None) -> bool:
    """True when IFRC's appeal code carries no country: a regional or global appeal."""
    return bool(code) and not COUNTRY_CODE.match(code.strip().upper())


def code_country(code: str | None) -> str | None:
    """The country in IFRC's appeal code (MDRKE075 -> KE), or None when the code has none or its two letters are
    not a country code Relief knows (MDRTP005: IFRC's older "TP" for Timor-Leste)."""
    m = COUNTRY_CODE.match((code or "").strip().upper())
    return m.group(1) if m and places.point(m.group(1)) else None


def is_anticipatory(a: dict) -> bool:
    """True for an allocation made ahead of a forecast or expected hazard, read from GO's appeal type and from
    IFRC's own name for the appeal."""
    return a.get("atype_display") in ANTICIPATORY_TYPES or bool(ANTICIPATORY.search(a.get("name") or ""))


def go_country_ids(appeals: list[dict]) -> dict[str, int]:
    """Alpha-2 code -> GO's own id for that country, from the country fields of the appeals read."""
    out: dict[str, int] = {}
    for a in appeals:
        c = a.get("country") or {}
        cc = (c.get("iso") or "").upper()
        if len(cc) == 2 and c.get("id") is not None:
            out.setdefault(cc, c["id"])
    return out


def parse_event(body: bytes) -> list[str]:
    """The countries GO's emergency record lists, as alpha-2 codes in GO's order. Nothing else of it is kept."""
    doc = json.loads(body)
    if not isinstance(doc, dict) or "countries" not in doc:
        raise ValueError("GO emergency reply has no countries list")
    out = []
    for c in doc.get("countries") or []:
        cc = ((c or {}).get("iso") or "").upper()
        if len(cc) == 2 and cc not in out:
            out.append(cc)
    return out


def record(a: dict, country_ids: dict[str, int] | None = None) -> dict | None:
    """One appeal as Relief keeps it, or None when neither GO nor the appeal's code gives a country appeal its country.
    A regional appeal that GO files under a region, not a country, has `country` None. A regional or global appeal
    (module notes) gains `regional` and `office`; an appeal placed by its code gains `country_from_code` and `recorded_country`; an anticipatory
    allocation gains `anticipatory`. No other record changes, so a country appeal's stored hash stays the same.
    `country_ids` (go_country_ids) gives an appeal placed by its code, with no emergency, its country's GO page."""
    c = a.get("country") or {}
    go_cc = (c.get("iso") or "").upper()
    go_cc = go_cc if len(go_cc) == 2 else None
    cc, by_code = go_cc, False
    own = code_country(a.get("code"))
    if own and own != go_cc:
        named = places.countries_in(a.get("name") or "")[0] if go_cc else [own]
        if own in named and go_cc not in named:
            cc, by_code = own, True
    if not cc and not is_regional(a.get("code")):
        return None
    page_id = (country_ids or {}).get(cc, c.get("id")) if by_code else c.get("id")
    region_id = (a.get("region") or {}).get("id")
    page = REGION_PAGE.format(id=region_id) if not cc and region_id is not None else COUNTRY_PAGE.format(id=page_id)
    ev = a.get("event_details") or {}
    ev_id = a.get("event") or ev.get("id")
    req = _amount(a.get("amount_requested"))
    fund = _amount(a.get("amount_funded"))
    rec = {
        "key": f"ifrc:{a['id']}",
        "lane": "ifrc",
        "appeal_id": str(a["id"]),
        "code": a.get("code"),
        "name": (a.get("name") or "").strip(),
        "appeal_type": a.get("atype_display"),
        "hazard": ((a.get("dtype") or {}).get("name")),
        "status": a.get("status_display"),
        "country": cc,
        "country_name_ifrc": None if by_code else c.get("name"),
        "region": ((a.get("region") or {}).get("region_name")),
        "start_date": _day(a.get("start_date")),
        "end_date": _day(a.get("end_date")),
        "updated_at": a.get("real_data_update") or a.get("modified_at"),
        "amount_requested_chf": round(req, 2),
        "amount_funded_chf": round(fund, 2),
        "funded_share": round(fund / req, 3) if req > 0 else None,
        "people_targeted": a.get("num_beneficiaries"),
        "emergency_id": str(ev_id) if ev_id else None,
        "emergency_name": (ev.get("name") or "").strip() or None,
        "ifrc_severity": ev.get("ifrc_severity_level_display"),
        "url": EMERGENCY_PAGE.format(id=ev_id) if ev_id else page,
    }
    if by_code:
        rec["country_from_code"] = True
        rec["recorded_country"] = go_cc
    if is_anticipatory(a):
        rec["anticipatory"] = True
    if is_regional(a.get("code")):
        rec["regional"] = True
        rec["office"] = (a.get("sector") or "").strip() or None
    return rec


def poisson_tail(k: int, lam: float) -> float:
    """P(X >= k) for X ~ Poisson(lam)."""
    if k <= 0:
        return 1.0
    if lam <= 0:
        return 0.0
    term, cdf = math.exp(-lam), 0.0
    for i in range(k):
        if i:
            term *= lam / i
        cdf += term
    return max(0.0, min(1.0, 1.0 - cdf))


def place_context(history: list[dict], today: date) -> dict[str, dict]:
    """For each country: emergencies that drew their first appeal in the last RECENT_DAYS, against the country's own
    rate of such emergencies since BASELINE_START.

    An emergency is GO's emergency record (`emergency_id`), counted once per country at the start date of its first
    appeal there, however many appeals follow; an appeal with no emergency record counts as its own. The rate is
    measured on the window before the recent period, so the recent emergencies never raise their own baseline. It
    is a measurement of how unusual the count is for this place, not a warning. The plain appeal counts are kept
    beside it, and `anticipatory_last_90_days` says how many of the recent emergencies have only anticipatory
    allocations so far. Regional and global appeals are not counted: GO's country for them is where the appeal is
    recorded, not a place it serves."""
    start = baseline_start(today)
    recent_from = today - timedelta(days=RECENT_DAYS)
    base_days = (recent_from - start).days
    periods = base_days / RECENT_DAYS
    appeals: dict[str, list[int]] = {}
    units: dict[tuple[str, str], list] = {}    # (country, emergency) -> [first start, every appeal anticipatory]
    for i, r in enumerate(history):
        sd = r.get("start_date")
        if not sd or r.get("regional"):
            continue
        d = date.fromisoformat(sd)
        if d > today:
            continue
        unit = f"e{r['emergency_id']}" if r.get("emergency_id") else f"a{r.get('appeal_id') or f'#{i}'}"
        u = units.setdefault((r["country"], unit), [d, True])
        u[0] = min(u[0], d)
        u[1] = u[1] and bool(r.get("anticipatory"))
        if d >= start:
            appeals.setdefault(r["country"], [0, 0])[1 if d >= recent_from else 0] += 1
    counts: dict[str, list[int]] = {cc: [0, 0, 0] for cc in appeals}
    for (cc, _), (first, anticipatory) in units.items():
        if first < start or cc not in counts:
            continue
        counts[cc][1 if first >= recent_from else 0] += 1
        if first >= recent_from and anticipatory:
            counts[cc][2] += 1
    out = {}
    for cc, (before, recent, ahead) in counts.items():
        lam = before / periods if periods > 0 else 0.0
        out[cc] = {"emergencies_last_90_days": recent, "mean_per_90_days": round(lam, 3),
                   "baseline_window": f"{start.isoformat()} to {(recent_from - timedelta(days=1)).isoformat()}",
                   "emergencies_in_baseline": before,
                   "tail_probability": round(poisson_tail(recent, lam), 4),
                   "anticipatory_last_90_days": ahead,
                   "appeals_last_90_days": appeals[cc][1], "appeals_in_baseline": appeals[cc][0]}
    return out


def last_countries(previous: list[dict] | None) -> dict[str, list[str]]:
    """Emergency id -> the countries the last snapshot's regional records read for it (unread ones left out)."""
    out: dict[str, list[str]] = {}
    for r in previous or []:
        ev = r.get("emergency_id")
        if ev and r.get("regional") and not r.get("countries_unread") and isinstance(r.get("countries"), list):
            out.setdefault(ev, list(r["countries"]))
    return out


def add_countries(records: list[dict], read_event, previous: list[dict] | None = None) -> tuple[int, list[str]]:
    """Give each published regional record `countries`: the countries of its GO emergency (`read_event(id)` returns
    the reply's bytes), [] when it has no emergency. One read per emergency. A read that raises, or a reply that
    does not parse, fails only that emergency: its records keep the countries the previous snapshot's records had
    for it, or get [] and `countries_unread` when there is none. Returns (reads made, emergency ids not read)."""
    kept = last_countries(previous)
    seen: dict[str, list[str] | None] = {}
    failed: list[str] = []
    for r in records:
        if not r.get("regional"):
            continue
        ev = r.get("emergency_id")
        if ev and ev not in seen:
            try:
                seen[ev] = parse_event(read_event(ev))
            except Exception:  # noqa: BLE001 - a timeout, an HTTP error, or a reply that is not GO's record
                failed.append(ev)
                seen[ev] = kept.get(ev)
        got = seen[ev] if ev else []
        r["countries"] = list(got or [])
        if got is None:
            r["countries_unread"] = True
    return len(seen) - len(failed), sorted(failed)


def all_records(active: list[dict], history: list[dict]) -> list[dict]:
    """Every appeal read, de-duplicated on appeal id (the set `build` starts from), for the retention archive."""
    by_id: dict[str, dict] = {}
    ids = go_country_ids(active + history)
    for a in active + history:
        r = record(a, ids)
        if r is not None:
            by_id.setdefault(r["appeal_id"], r)
    return sorted(by_id.values(), key=lambda r: r["appeal_id"])


def build(active: list[dict], history: list[dict], today: date, earlier: list[dict] = ()) -> tuple[list[dict], dict]:
    """(published records, extra). Records are de-duplicated on appeal id. `earlier` is the read of appeals from before
    the baseline window: it only dates emergencies, and none of it is published or archived."""
    by_id: dict[str, dict] = {}
    skipped = 0
    ids = go_country_ids(active + history)
    for a in active + history:
        r = record(a, ids)
        if r is None:
            skipped += 1
            continue
        by_id.setdefault(r["appeal_id"], r)
    hist = [r for r in by_id.values()]
    older = [r for r in (record(a, ids) for a in earlier) if r is not None and r["appeal_id"] not in by_id]
    ctx = place_context(hist + older, today)
    recent_from = (today - timedelta(days=RECENT_DAYS)).isoformat()
    out = []
    for r in by_id.values():
        if r["status"] != "Active" and (r["start_date"] or "") < recent_from:
            continue
        r = dict(r)
        r["past_end_date"] = bool(r["end_date"] and r["end_date"] < today.isoformat() and r["status"] == "Active")
        r["place_context"] = None if r.get("regional") else ctx.get(r["country"])
        out.append(r)
    out.sort(key=lambda r: (r["start_date"] or "", r["appeal_id"]), reverse=True)
    extra = {"active": sum(1 for r in out if r["status"] == "Active"), "published": len(out),
             "baseline_appeals": len(hist), "earlier_appeals": len(older), "no_country": skipped,
             "regional": sum(1 for r in out if r.get("regional")),
             "regional_in_baseline": sum(1 for r in hist if r.get("regional")),
             "placed_by_code": sum(1 for r in out if r.get("country_from_code")),
             "anticipatory": sum(1 for r in out if r.get("anticipatory")),
             "baseline_start": baseline_start(today).isoformat(), "recent_days": RECENT_DAYS}
    return out, extra
