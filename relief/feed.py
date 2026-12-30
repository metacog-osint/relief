"""Build Relief's contract-v2 feed (tic-feed/2, GeoJSON) from the collected records.

One item per IFRC appeal and per WHO outbreak notice: kind "observation", status_class "reported". Each is the
publisher's own report (source grade A2). No probability is stated. Tier is "routine" unless an indicator's
threshold is met (16 Nov 2026), then "anomaly", a measurement against the place's own past, never a warning:

- RL-IND-1: an appeal that started in the last 90 days, in a country where at least 2 emergencies drew their first
  appeal in those 90 days and the Poisson tail probability of that many is below 0.01 at the country's rate over
  the ten years before (`place_context`). An emergency with several appeals counts once (relief-0.5).
- RL-IND-2: a WHO notice naming a country WHO had not named in the 730 days before (`prior_notices_730_days`).
- RL-IND-3: a country's UN-coordinated plan whose intersectoral people in need is at least 25% above last year's
  plan for that country (`needs`, from OCHA HPC via HDX HAPI). Since 18 Nov 2026.
- RL-IND-4: a ReliefWeb disaster, or a country as ReliefWeb's main country of a report, with at least 10 reports in
  the last 7 days and a tail probability below 0.01 at its own weekly mean over the 12 weeks before (`reports`).
  Since 18 Nov 2026; since relief-0.14 the tail allows for reports arriving in bursts (`reliefweb.burst_tail`).
- RL-IND-5: a country whose retail food prices (WFP market monitoring, via HDX HAPI) rose by a median of at least
  10% in its latest month: level "high" from 10% to 25%, "severe" over 25% (HDX Signals' rule for WFP market
  prices). Since 23 Dec 2026 (relief-0.6). A median of 5 times the month before or more, or a fifth or less, is held
  back and never marked (`foodprices.hold`, relief-0.15).
- RL-IND-6: a country whose INFORM Severity Index score (ACAPS for INFORM, via HDX) is at least 6 and higher than
  its highest score in the twelve months before, on the same scale, with at least 6 of those months scored (HDX
  Signals' rule for INFORM Severity). Since 23 Dec 2026 (relief-0.7).

`rule()` is the one statement of all six; the build and `check` both call it.
"""
from __future__ import annotations

import hashlib
import re
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "doctrine" / "kit" / "python"))
from tic_doctrine import CONTRACT, __version__ as KIT_VERSION, geo, ladder  # noqa: E402

from . import places  # noqa: E402

PROGRAM = "relief"
NAME = "Relief"
SITE = "https://relief.theintelligence.company"
METHOD = "relief-0.15"  # 0.2: RL-IND-1/2 (16 Nov 2026); 0.3: HAPI and ReliefWeb lanes, RL-IND-3/4 (18 Nov);
#                        0.4: regional and global IFRC appeals placed by their emergency's countries (26 Nov);
#                        0.5: RL-IND-1 counts emergencies, not appeals; anticipatory allocations tagged; an appeal
#                        whose GO country is missing or contradicted by its name is placed by its code (9 Dec);
#                        0.6: WFP food-price lane and RL-IND-5 (23 Dec);
#                        0.7: INFORM Severity lane and RL-IND-6 (23 Dec);
#                        0.8: ECDC public health events lane, no indicator (23 Dec)
#                        0.9: WHO and ECDC items name each other on a shared disease and country; a WHO title's
#                        bare hyphen before a place splits it ("infection-India") (23 Dec)
LANGUAGE_KEY = "https://github.com/metacog-osint/tic-doctrine/blob/main/docs/language-key.md"
CONTRACT_REV = "2.2"  # feed contract revision 2.2; last_change is filled by the kit's history step

SOURCES = {
    "ifrc": {"id": "ifrc-go-appeals", "publisher": "International Federation of Red Cross and Red Crescent "
                                                   "Societies (IFRC), GO platform",
             "licence": "IFRC GO terms: non-commercial use with credit; analyses allowed; the data bank is not "
                        "copied or redistributed in bulk",
             "independence_group": "ifrc", "source_type": "humanitarian organisation (own appeals)",
             "descriptor": "IFRC's own record of an Emergency Appeal or DREF allocation it launched: hazard, "
                           "country, amounts requested and funded in CHF, people targeted, dates."},
    "who": {"id": "who-don", "publisher": "World Health Organization (WHO), Disease Outbreak News",
            "licence": "WHO website terms: extracts for research with acknowledgement of WHO, not for commercial "
                       "use; title, date and link only, no notice text republished",
            "independence_group": "who", "source_type": "official notice (UN agency)",
            "descriptor": "WHO's Disease Outbreak News notice of an acute public health event, usually after a "
                          "member state's notification under the International Health Regulations."},
    "hapi": {"id": "hdx-hapi", "publisher": "OCHA Financial Tracking Service (FTS), via HDX HAPI (OCHA Centre for "
                                            "Humanitarian Data)",
             "licence": "CC BY-IGO 3.0 (HDX dataset global-requirements-and-funding-data): credit OCHA FTS, link the "
                        "licence, say what was changed",
             "licence_url": "https://creativecommons.org/licenses/by/3.0/igo/",
             "independence_group": "ocha-fts", "source_type": "UN coordination body (funding records)",
             "descriptor": "OCHA FTS's record of a UN-coordinated humanitarian plan or appeal for a country: what it "
                           "requires and how much funding has been reported against it, in US dollars."},
    "reliefweb": {"id": "reliefweb-api", "publisher": "ReliefWeb (OCHA)",
                  "licence": "ReliefWeb terms and conditions: personal, non-commercial use; no redistribution or "
                             "compilation, so counts, ids, dates and links only, no ReliefWeb text",
                  "independence_group": "reliefweb", "source_type": "UN information service (disaster tracking)",
                  "descriptor": "ReliefWeb's own record of a disaster it tracks (GLIDE number, type, countries, "
                                "status, dates) and the number of reports it posted, counted by Relief."},
}
NEEDS_SOURCE = {"id": "hdx-hapi-needs", "publisher": "OCHA Humanitarian Programme Cycle (Humanitarian Needs "
                                                     "Overviews), via HDX HAPI",
                "licence": "CC BY-IGO 3.0 (HDX dataset global-hpc-hno): credit OCHA, link the licence, say what was "
                           "changed",
                "licence_url": "https://creativecommons.org/licenses/by/3.0/igo/",
                "independence_group": "ocha-hpc", "source_type": "UN coordination body (needs assessment)",
                "descriptor": "OCHA's intersectoral count of people in need and people targeted in a country's "
                              "humanitarian response plan, from its Humanitarian Needs Overview."}
SOURCES["foodprices"] = {
    "id": "hdx-hapi-foodprices", "publisher": "World Food Programme (WFP) market monitoring, via HDX HAPI (OCHA "
                                              "Centre for Humanitarian Data)",
    "licence": "CC BY-IGO 3.0 (HDX dataset global-wfp-food-prices): credit WFP, link the licence, say what was "
               "changed; Relief publishes its own national medians and changes, not the market prices",
    "licence_url": "https://creativecommons.org/licenses/by/3.0/igo/",
    "independence_group": "wfp", "source_type": "UN agency (market price monitoring)",
    "descriptor": "WFP's monthly retail prices of staple foods in a country's markets, as its market monitoring "
                  "records them, in local currency."}
SOURCES["severity"] = {
    "id": "inform-severity", "publisher": "INFORM Severity Index (INFORM; data collection and analysis ACAPS, "
                                          "methodology European Commission Joint Research Centre), via HDX",
    "licence": "CC BY 4.0 (HDX dataset inform-global-crisis-severity-index): credit INFORM and ACAPS, link the "
               "licence, say what was changed; Relief adds the country's highest score in the year before",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "independence_group": "acaps", "source_type": "humanitarian analysis organisation (composite index)",
    "descriptor": "ACAPS's monthly INFORM Severity Index for a country's humanitarian crisis: a 1 to 10 composite "
                  "of the crisis's impact, the conditions of the people affected and its complexity."}
SOURCES["ecdc"] = {
    "id": "ecdc-events", "publisher": "European Centre for Disease Prevention and Control (ECDC), public health events",
    "licence": "CC BY 4.0 (ECDC intellectual property notice): credit ECDC, link the licence, say what was changed; "
               "title, status, dates and link only, no entry text",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "independence_group": "ecdc", "source_type": "official notice (EU agency, epidemic intelligence)",
    "descriptor": "ECDC's listing of an outbreak it follows through epidemic intelligence, updated as the event "
                  "develops: often a report first made by a national public health authority or WHO."}
REQUIREMENT = {"ifrc": ["RL-PIR-1", "RL-PIR-2", "RL-EEI-1"], "who": ["RL-PIR-3"],
               "hapi": ["RL-PIR-4", "RL-EEI-2"], "reliefweb": ["RL-PIR-5", "RL-EEI-3"],
               "foodprices": ["RL-PIR-6", "RL-EEI-4"], "severity": ["RL-PIR-7", "RL-EEI-5"],
               "ecdc": ["RL-PIR-8"]}


# Thresholds set 16 Nov 2026.
IND1_P = 0.01        # RL-IND-1: tail probability strictly below this
IND1_MIN = 2         # RL-IND-1: at least this many emergencies with a first appeal in the window
RECENT_DAYS = 90     # the window place_context counts (ifrc.RECENT_DAYS)
IND3_RISE = 0.25     # RL-IND-3: people in need at least 25% above last year's plan (18 Nov 2026)
IND4_MIN = 10        # RL-IND-4: at least this many reports in 7 days (18 Nov 2026)
IND4_P = 0.01        # RL-IND-4: tail probability strictly below this
IND5_HIGH = 0.10     # RL-IND-5: a median month-on-month rise from 10% to 25% is level high (23 Dec 2026)
IND5_SEVERE = 0.25   # RL-IND-5: over 25% is level severe
IND6_MIN = 6.0       # RL-IND-6: an INFORM Severity score of at least this (HDX Signals' floor, 1 to 10 scale)
IND6_PAST = 6        # RL-IND-6: at least this many scored months, on the same scale, in the twelve before


def recent_from(generated: str) -> str:
    """First day of the 90-day window for a collection at `generated` (ISO UTC)."""
    return (date.fromisoformat(generated[:10]) - timedelta(days=RECENT_DAYS)).isoformat()


def ind1_count(pc: dict) -> int:
    """The count RL-IND-1 rests on: emergencies with a first appeal in the window. A record kept from a run before
    relief-0.5 (a lane's last good copy) has only the appeal count its tail probability was worked from."""
    n = pc.get("emergencies_last_90_days")
    return pc.get("appeals_last_90_days", 0) if n is None else n


def ind1(pc: dict | None, start_date: str | None, window_start: str) -> bool:
    return bool(pc and start_date and start_date >= window_start
                and ind1_count(pc) >= IND1_MIN
                and pc.get("tail_probability") is not None and pc["tail_probability"] < IND1_P)


def ind2(prior: dict | None) -> list[str]:
    """Countries in the notice that WHO had not named in the 730 days before (empty if the read is too short)."""
    return sorted(cc for cc, n in (prior or {}).items() if n == 0)


def ind3(needs: dict | None) -> bool:
    if not needs:
        return False
    pin, prev = needs.get("people_in_need"), needs.get("people_in_need_prior_year")
    return bool(pin is not None and prev and pin >= prev * (1 + IND3_RISE))


def ind4(rep: dict | None) -> bool:
    return bool(rep and rep.get("reports_last_7_days", 0) >= IND4_MIN
                and rep.get("tail_probability") is not None and rep["tail_probability"] < IND4_P)


def ind5(fp: dict | None) -> str | None:
    """HDX Signals' level for a country's median month-on-month food price change: high, severe or None."""
    ch = (fp or {}).get("change")
    if not isinstance(ch, (int, float)):
        return None
    return "severe" if ch > IND5_SEVERE else "high" if ch >= IND5_HIGH else None


def ind6(sv: dict | None) -> bool:
    """HDX Signals' INFORM Severity rule: at least 6, and higher than every score in the year before."""
    sv = sv or {}
    past = [v for v in (sv.get("past") or {}).values() if isinstance(v, (int, float))]
    score = sv.get("score")
    return (isinstance(score, (int, float)) and sv.get("scale") == "1-10" and score >= IND6_MIN
            and len(past) >= IND6_PAST and score > max(past))


def rule(lane: str, r: dict, generated: str) -> dict | None:
    """The anomaly a record meets, or None. `r` is a collected record (or an item's equivalent fields)."""
    if lane == "ecdc":   # ECDC's events carry no indicator yet: every item is routine
        return None
    if lane == "severity":
        sv = r.get("severity")
        if not ind6(sv):
            return None
        months = sorted(sv["past"])
        return {"indicator": "RL-IND-6",
                "baseline_ref": {"id": f"relief-inform-severity-{r['country']}", "type": "rolling",
                                 "version": METHOD, "window": f"{months[0]} to {months[-1]}"}}
    if lane == "foodprices":
        fp = r.get("food_prices")
        level = ind5(fp)
        if not level:
            return None
        return {"indicator": "RL-IND-5", "level": level,
                "baseline_ref": {"id": f"relief-wfp-prices-{r['country']}", "type": "rolling", "version": METHOD,
                                 "window": f"the month before: {fp['prior_month']}"}}
    if lane == "hapi":
        if not ind3(r.get("needs")):
            return None
        return {"indicator": "RL-IND-3",
                "baseline_ref": {"id": f"relief-hpc-needs-{r['country']}", "type": "fixed", "version": METHOD,
                                 "window": f"the country's {int(r['year']) - 1} plan"}}
    if lane == "reliefweb":
        rp = r.get("reports")
        if not ind4(rp):
            return None
        tag = f"disaster-{r['disaster_id']}" if r.get("record") == "disaster" else f"country-{r['country']}"
        return {"indicator": "RL-IND-4",
                "baseline_ref": {"id": f"relief-reliefweb-reports-{tag}", "type": "rolling", "version": METHOD,
                                 "window": "the 12 weeks before the last 7 days"}}
    if lane == "ifrc":
        pc = r.get("place_context")
        if not ind1(pc, r.get("start_date"), recent_from(generated)):
            return None
        return {"indicator": "RL-IND-1",
                "baseline_ref": {"id": f"relief-ifrc-appeals-{r['country']}", "type": "rolling", "version": METHOD,
                                 "window": f"{pc['baseline_window']}: the ten years before the last 90 days"}}
    first = ind2(r.get("prior_notices_730_days"))
    if not first:
        return None
    return {"indicator": "RL-IND-2", "countries": first,
            "baseline_ref": {"id": "relief-who-don-" + "-".join(first), "type": "rolling", "version": METHOD,
                             "window": "the 730 days before the notice"}}


def _pct(p: float) -> str:
    return "under 0.1%" if p < 0.001 else f"{p * 100:.1f}%"


def item_id(key: str) -> str:
    lane = key.split(":", 1)[0]
    return f"RL-{lane.upper()}-{hashlib.sha256(key.encode('utf-8')).hexdigest()[:10]}"


def _geometry(ccs: list[str]):
    pts = []
    for cc in ccs:
        p = places.point(cc)
        if p:
            pts.append([p[1], p[0]])
    if not pts:
        return None
    return {"type": "Point", "coordinates": pts[0]} if len(pts) == 1 else {"type": "MultiPoint", "coordinates": pts}


def _name(cc: str) -> str:
    return geo.name(cc) or {"RE": "Réunion", "YT": "Mayotte", "GP": "Guadeloupe", "MQ": "Martinique",
                            "GF": "French Guiana"}.get(cc, cc)


def _day_text(d: str | None) -> str:
    if not d:
        return "an unstated date"
    x = date.fromisoformat(d)
    return f"{x.day} {x.strftime('%b %Y')}"


def _utc(ts: str | None) -> str | None:
    """'2026-11-10 17:24:01+00:00' or '...Z' -> '2026-11-10T17:24:01Z' (seconds kept, fractions dropped)."""
    if not ts:
        return None
    s = ts.replace(" ", "T")
    s = s.split("+")[0].rstrip("Z").split(".")[0]
    return s + "Z" if len(s) >= 19 else None


def _chf(x: float) -> str:
    return f"CHF {x:,.0f}"


def ifrc_countries(r: dict) -> list[str]:
    """The countries an appeal item is placed in: its own country, or for a regional or global appeal the
    countries of its GO emergency (never the country GO records it under, unless the emergency lists it too)."""
    return list(r.get("countries") or []) if r.get("regional") else [r["country"]]


def ifrc_summary(r: dict, generated: str | None = None) -> str:
    if r.get("regional"):
        kind = {"DREF": "a multi-country DREF allocation", "Emergency Appeal": "a multi-country Emergency Appeal"}.get(
            r["appeal_type"], f"a multi-country appeal ({r['appeal_type']})")
        if not r.get("country"):        # GO names a region only: nothing says how many countries it serves
            kind = {"DREF": "a DREF allocation", "Emergency Appeal": "an Emergency Appeal"}.get(r["appeal_type"], "an appeal")
        ccs = ifrc_countries(r)
        names = ", ".join(_name(c) for c in ccs)
        office = f" ({r['office']})" if r.get("office") else ""
        bits = [f"IFRC launched {kind}" + (f" ({r['hazard']})" if r.get("hazard") else "")
                + f" on {_day_text(r['start_date'])}.",
                (f"GO lists the emergency's {'country' if len(ccs) == 1 else 'countries'} as {names}."
                 if ccs else "Relief could not read GO's emergency record for its countries in this run."
                 if r.get("countries_unread") else "GO lists no country for the emergency."),
                f"IFRC's code {r['code']} marks a regional or global appeal; GO records it under "
                + (f"{_name(r['country'])}{office}, which is not counted as that country's appeal." if r.get("country")
                   else f"{r.get('country_name_ifrc') or 'no country'}{office}.")]
    else:
        kind = {"DREF": "a DREF allocation", "Emergency Appeal": "an Emergency Appeal"}.get(
            r["appeal_type"], f"an appeal ({r['appeal_type']})")
        bits = [f"IFRC launched {kind} for {_name(r['country'])}"
                + (f" ({r['hazard']})" if r.get("hazard") else "") + f" on {_day_text(r['start_date'])}."]
        if r.get("country_from_code"):
            bits.append(f"IFRC's code {r['code']} places it in {_name(r['country'])}; GO "
                        + (f"records it under {_name(r['recorded_country'])}." if r.get("recorded_country")
                           else "records no country for it."))
    if r.get("anticipatory"):
        bits.append("Its type or name marks an anticipatory allocation, made ahead of a forecast or expected hazard.")
    money = f"{_chf(r['amount_requested_chf'])} requested"
    if r.get("funded_share") is not None:
        money += f", {_chf(r['amount_funded_chf'])} funded ({r['funded_share']:.0%})"
    if r.get("people_targeted"):
        money += f", {r['people_targeted']:,} people targeted"
    bits.append(money[0].upper() + money[1:] + ".")
    if r["status"] == "Active":
        bits.append(f"Active; IFRC lists the end date as {_day_text(r['end_date'])}"
                    + (", which has passed" if r.get("past_end_date") else "") + ".")
    else:
        bits.append(f"Status: {r['status']}.")
    pc = r.get("place_context")
    if pc:
        bits.append(place_text(_name(r["country"]), pc))
        if generated and rule("ifrc", r, generated):
            bits.append(f"Unusual for {_name(r['country'])} (RL-IND-1): at that average, the chance of "
                        f"{ind1_count(pc)} or more in 90 days is {_pct(pc['tail_probability'])}, below "
                        f"the 1% threshold.")
    return " ".join(bits)


def place_text(name: str, pc: dict) -> str:
    """One sentence on the country's count against its own past. An emergency with several appeals counts once."""
    n, appeals = pc.get("emergencies_last_90_days"), pc["appeals_last_90_days"]
    if n is None:  # a record from a run before relief-0.5: appeals were counted
        return (f"{name} has had {appeals} IFRC appeal{'' if appeals == 1 else 's'} start in the last 90 days, "
                f"against an average of {pc['mean_per_90_days']:.2f} per 90 days over {pc['baseline_window']}.")
    notes = []
    if appeals != n:
        notes.append(f"{appeals} appeal{'' if appeals == 1 else 's'} in all")
    ahead = pc.get("anticipatory_last_90_days") or 0
    if ahead:
        notes.append(f"{ahead} of them with only anticipatory allocations so far" if n > 1 else
                     "with only anticipatory allocations so far")
    return (f"{name} has had {n} emergenc{'y' if n == 1 else 'ies'} draw a first IFRC appeal in the last 90 days"
            + (f" ({'; '.join(notes)})" if notes else "") + f", against an average of {pc['mean_per_90_days']:.2f} "
            f"per 90 days over {pc['baseline_window']}.")


def who_summary(r: dict) -> str:
    where = ", ".join([_name(c) for c in r["countries"]] + r["regions"]) or r.get("place") or "no place stated"
    bits = [f"WHO published a Disease Outbreak News notice on {_day_text(r['published_day'])}: {r['disease']}, "
            f"{where}."]
    prior = r.get("prior_notices_730_days")
    if prior:
        for cc, n in prior.items():
            bits.append(f"First WHO notice naming {_name(cc)} in two years." if n == 0 else
                        f"WHO's {n + 1}{_ordinal(n + 1)} notice naming {_name(cc)} in two years.")
    if ind2(prior):
        bits.append(f"Relief marks this unusual for {', '.join(_name(c) for c in ind2(prior))} (RL-IND-2).")
    bits += [_ecdc_text(m) for m in r.get("ecdc_match") or []]
    bits.append("WHO publishes a notice after it has verified the event, often weeks after the first report.")
    return " ".join(bits)


def _usd(x: float | None) -> str:
    return "USD " + (f"{x / 1e9:,.2f} billion" if x and x >= 1e9 else f"{x / 1e6:,.1f} million" if x and x >= 1e6
                     else f"{(x or 0):,.0f}")


def hapi_title(r: dict) -> str:
    name = r["appeal_name"] or r["appeal_code"]
    if r["appeal_type"] == "Regional response plan":
        name += f" ({_name(r['country'])})"
    return f"UN humanitarian plan: {name}"


def hapi_summary(r: dict) -> str:
    bits = [f"OCHA's Financial Tracking Service records {r['appeal_name'] or r['appeal_code']} ({r['appeal_type']}, "
            f"{r['year']}) for {_name(r['country'])}: {_usd(r['requirements_usd'])} required, "
            f"{_usd(r['funding_usd'])} funded"
            + (f" ({r['funded_share']:.0%})." if r.get("funded_share") is not None else ".")]
    pp = r.get("prior_year_plan")
    if pp:
        bits.append(("The plan of this type for the year before" if r.get("carried") else "Last year's plan of this type")
                    + f" ({pp['appeal_code']}): {_usd(pp['requirements_usd'])} required, "
                    + (f"{pp['funded_share']:.0%} funded." if pp.get("funded_share") is not None else "funding unstated."))
    n = r.get("needs")
    if n and n.get("people_in_need") is not None:
        counts = (f"The {r['year']} needs figure is not published yet. The {n['year']} figures counted" if n.get("carried")
                  else "The plan counts")
        s = f"{counts} {n['people_in_need']:,} people in need"
        if n.get("people_targeted"):
            s += f" and {'targeted' if n.get('carried') else 'targets'} {n['people_targeted']:,}"
        if not n.get("carried"):
            s += f" in {n['year']}"
        if n.get("people_in_need_prior_year"):
            ch = n["people_in_need"] / n["people_in_need_prior_year"] - 1
            s += f", against {n['people_in_need_prior_year']:,} in need in {n['year'] - 1} ({ch:+.0%})"
        bits.append(s + ".")
        if ind3(n):
            bits.append(f"Unusual for {_name(r['country'])} (RL-IND-3): people in need are at least 25% above "
                        + ("the plan for the year before." if r.get("carried") else "last year's plan."))
    if r.get("carried"):
        bits.append(f"This is the {r['year']} plan: FTS lists "
                    + (f"its {r['year'] + 1} successor without a required amount so far." if r.get("successor_listed") else
                       f"no {r['year'] + 1} plan that follows it yet."))
    bits.append("FTS counts the funding reported to it against the plan.")
    return " ".join(bits)


def rw_title(r: dict) -> str:
    if r.get("record") == "country":
        return f"ReliefWeb reporting on {_name(r['country'])}: {r['reports']['reports_last_7_days']} reports in 7 days"
    return f"ReliefWeb disaster: {r.get('hazard') or 'disaster'}, {_where(r['countries'])}, from " \
           f"{_day_text(r.get('event_day'))}"


def _where(ccs: list[str], most: int = 3) -> str:
    names = [_name(c) for c in ccs]
    if not names:
        return "no country stated"
    return ", ".join(names) if len(names) <= most else ", ".join(names[:most]) + f" and {len(names) - most} more"


def rw_summary(r: dict) -> str:
    rp = r["reports"]
    count = (f"{rp['reports_last_7_days']} report{'' if rp['reports_last_7_days'] == 1 else 's'} in the last 7 days, "
             f"against an average of {rp['mean_per_week']:.2f} per week over the {rp['baseline_weeks']} weeks before")
    if r.get("record") == "country":
        bits = [f"ReliefWeb posted {count}, with {_name(r['country'])} as the main country of the report."]
    else:
        where = ", ".join(_name(c) for c in r["countries"]) or "no country stated"
        bits = [f"ReliefWeb tracks this disaster ({r.get('hazard') or 'type not stated'}) in {where}"
                + (f", GLIDE {r['glide']}" if r.get("glide") else "")
                + f"; event date {_day_text(r.get('event_day'))}, status {r.get('status')}.",
                f"ReliefWeb posted {count.replace(' in the last 7 days', ' on it in the last 7 days', 1)}."]
    if ind4(rp):
        bits.append(f"Unusual (RL-IND-4): at that average, the chance of {rp['reports_last_7_days']} or more in a "
                    f"week is {_pct(rp['tail_probability'])}, below the 1% threshold. The chance allows for reports "
                    "arriving in bursts.")
    bits.append("A count of reports measures reporting attention, not need.")
    return " ".join(bits)


def _month_text(m: str) -> str:
    return date(int(m[:4]), int(m[5:7]), 1).strftime("%B %Y")


def fp_title(r: dict) -> str:
    fp = r["food_prices"]
    if fp.get("held"):
        return f"Food prices, {_name(r['country'])}: change held back for {_month_text(fp['month'])}"
    return f"Food prices, {_name(r['country'])}: {fp['change']:+.0%} in {_month_text(fp['month'])}"


def held_text(fp: dict) -> str:
    """What a held-back food price record says instead of a change."""
    q = fp["held"]["median_ratio"]
    n = f"{q:.0f} times" if q >= 1 else f"{q:.0%} of"
    return (f"In WFP's file the median food costs {n} what it did the month before. A move that large in at least half "
            "of the foods at once is more likely a new unit or currency in the file than a change in prices, so Relief gives no change "
            "and does not mark the country.")


def fp_summary(r: dict) -> str:
    fp = r["food_prices"]
    if fp.get("held"):
        return (f"WFP's market monitoring prices {fp['series']} retail food series in {_name(r['country'])} in both "
                f"{_month_text(fp['prior_month'])} and {_month_text(fp['month'])}, its latest pair of months. "
                f"{held_text(fp)} Prices are in local currency"
                + (f" ({', '.join(fp['currencies'])})." if fp.get("currencies") else "."))
    bits = [f"WFP's market monitoring prices {fp['series']} retail food series in {_name(r['country'])} in both "
            f"{_month_text(fp['prior_month'])} and {_month_text(fp['month'])}, its latest pair of months. The median "
            f"change in their national price (the median across the markets priced in both months) is "
            f"{fp['change']:+.1%}; {fp['series_rising']} rose and {fp['series_falling']} fell."]
    up = [s for s in fp.get("largest_rises") or [] if s["change"] > 0]
    if up:
        bits.append("Largest rises: " + "; ".join(f"{s['commodity']} ({s['unit']}) {s['change']:+.0%}" for s in up)
                    + ".")
    level = ind5(fp)
    if level:
        bits.append(f"Unusual (RL-IND-5): a rise of {'over 25%' if level == 'severe' else '10% to 25%'} is level "
                    f"{level} by HDX Signals' rule for WFP market prices.")
    bits.append("Prices are in local currency" + (f" ({', '.join(fp['currencies'])})" if fp.get("currencies") else "")
                + ", so a fall in the currency shows as a rise in prices.")
    return " ".join(bits)


def sev_title(r: dict) -> str:
    sv = r["severity"]
    return f"INFORM Severity, {_name(r['country'])}: {sv['score']:.1f} in {_month_text(sv['month'])}"


def sev_summary(r: dict) -> str:
    sv, cr = r["severity"], r.get("crisis") or {}
    cat = f", category {sv['category_name']}" if sv.get("category_name") else ""
    bits = [f"The INFORM Severity Index (ACAPS) scores {_name(r['country'])} {sv['score']:.1f} on its 1 to 10 scale "
            f"in {_month_text(sv['month'])}{cat}, for {cr.get('name') or 'its crisis'}."]
    if sv.get("trend"):
        bits.append(f"ACAPS's trend over the last three months: {sv['trend'].lower()}.")
    if sv.get("past_max") is not None:
        bits.append(f"Its highest score in the {sv['past_months']} scored months before, on the same scale, was "
                    f"{sv['past_max']:.1f}.")
    if ind6(sv):
        bits.append("Unusual (RL-IND-6): at least 6 and higher than any score in the year before, by HDX Signals' "
                    "rule for INFORM Severity.")
    bits.append("The index is ACAPS's composite of the crisis's impact, people's conditions and its complexity; it "
                "is not a count of need.")
    return " ".join(bits)


def ecdc_title(r: dict) -> str:
    return f"ECDC outbreak entry: {r['title']}"


def ecdc_summary(r: dict) -> str:
    where = ", ".join([_name(c) for c in r["countries"]] + r["regions"]) or r.get("place") or "no place stated"
    n = r.get("updates") or 1
    bits = [f"ECDC lists this outbreak among its public health events: {r['disease']}, {where}. "
            f"Status {(r.get('status') or 'not stated').lower()}; latest update {_day_text(r['latest_update_day'])}."]
    if n > 1:
        bits.append(f"{n} updates since {_day_text(r['first_update_day'])}"
                    + ("." if r.get("first_update_complete") else " (the read does not reach the first)."))
    else:
        bits.append("One update so far.")
    bits += [_who_text(m) for m in r.get("who_match") or []]
    bits.append("ECDC follows events through epidemic intelligence; an entry often relays a national authority's or "
                "WHO's report.")
    return " ".join(bits)


# WHO and ECDC name the same disease in different words ("Influenza A(H5N1)" and "Avian influenza A(H5N1) human
# cases"), so each title is read for these keys. Two items share a disease when they share a key. A flu subtype is
# its own key ("flu-h5n1"); "A(H5)" alone does not match "A(H5N1)".
DISEASE_KEYS = (
    ("mers", r"\bmers\b|middle east respiratory"), ("nipah", r"\bnipah\b"), ("ebola", r"\bebola\b"),
    ("sudan virus", r"\bsudan virus\b"), ("marburg", r"\bmarburg\b"), ("mpox", r"\bmpox\b|\bmonkeypox\b"),
    ("chikungunya", r"\bchikungunya\b"), ("dengue", r"\bdengue\b"), ("zika", r"\bzika\b"),
    ("yellow fever", r"\byellow fever\b"), ("cholera", r"\bcholera\b"), ("measles", r"\bmeasles\b"),
    ("polio", r"\bpolio"), ("diphtheria", r"\bdiphtheria\b"), ("meningococcal", r"\bmeningococc"),
    ("botulism", r"\bbotulism\b"), ("plague", r"\bplague\b"), ("anthrax", r"\banthrax\b"), ("lassa", r"\blassa\b"),
    ("rift valley fever", r"\brift valley\b"), ("crimean-congo", r"\bcrimean-congo\b"), ("west nile", r"\bwest nile\b"),
    ("hantavirus", r"\bhanta"), ("oropouche", r"\boropouche\b"), ("malaria", r"\bmalaria\b"),
    ("legionnaires", r"\blegionell|\blegionnaires"), ("hepatitis e", r"\bhepatitis e\b"),
)
ECDC_JOIN_DAYS = 90


def disease_keys(text: str | None) -> set[str]:
    t = places.norm(text or "")
    keys = {k for k, pat in DISEASE_KEYS if re.search(pat, t)}
    keys |= {f"flu-{m}" for m in re.findall(r"\ba\((h\d+n\d+)\)", t)}
    return keys


def _near(day: str | None, first: str | None, last: str | None, days: int = ECDC_JOIN_DAYS) -> bool:
    """True when `day` falls within `days` of the span first..last (all ISO days)."""
    if not (day and last):
        return False
    d = date.fromisoformat(day[:10])
    lo = date.fromisoformat((first or last)[:10]) - timedelta(days=days)
    return lo <= d <= date.fromisoformat(last[:10]) + timedelta(days=days)


def join_outbreaks(records: list[dict]) -> None:
    """Attach `ecdc_match` to each WHO record and `who_match` to each ECDC record: the other lane's items with a
    shared disease key and a shared country, where the WHO notice's day falls within 90 days of the ECDC event's
    first to latest update. A join on held fields only (disease words, countries, days); it says the two publishers
    name the same disease in the same country at about the same time, not that they describe one event."""
    who = [r for r in records if r["lane"] == "who"]
    ecdc = [r for r in records if r["lane"] == "ecdc"]
    keys = {id(r): disease_keys(r.get("disease") or r.get("title")) for r in who + ecdc}
    for r in who + ecdc:
        r.pop("ecdc_match", None), r.pop("who_match", None)
    for w in who:
        for e in ecdc:
            shared = sorted(set(w["countries"]) & set(e["countries"]))
            if not (shared and keys[id(w)] & keys[id(e)]
                    and _near(w.get("published_day"), e.get("first_update_day"), e.get("latest_update_day"))):
                continue
            w.setdefault("ecdc_match", []).append(
                {"event_id": e["event_id"], "title": e["title"], "countries": shared, "status": e.get("status"),
                 "updates": e.get("updates"), "first_update_day": e.get("first_update_day"),
                 "latest_update_day": e.get("latest_update_day"), "url": e["url"]})
            e.setdefault("who_match", []).append(
                {"don_id": w.get("don_id"), "title": w["title"], "countries": shared,
                 "published_day": w.get("published_day"), "url": w["url"]})


def _ecdc_text(m: dict) -> str:
    n = m.get("updates") or 1
    return (f"ECDC lists an event of the same disease naming {', '.join(_name(c) for c in m['countries'])}: "
            f"\"{m['title']}\" ({m['event_id']}), {n} update{'s' if n != 1 else ''}, latest "
            f"{_day_text(m['latest_update_day'])}, status {(m.get('status') or 'not stated').lower()}.")


def _who_text(m: dict) -> str:
    return (f"WHO published a Disease Outbreak News notice of the same disease naming "
            f"{', '.join(_name(c) for c in m['countries'])} on {_day_text(m['published_day'])}: \"{m['title']}\".")


def summary(r: dict, generated: str) -> str:
    lane = r["lane"]
    if lane == "ecdc":
        return ecdc_summary(r)
    if lane == "severity":
        return sev_summary(r)
    if lane == "foodprices":
        return fp_summary(r)
    if lane == "ifrc":
        return ifrc_summary(r, generated)
    if lane == "who":
        return who_summary(r)
    if lane == "hapi":
        return hapi_summary(r)
    return rw_summary(r)


def _ordinal(n: int) -> str:
    return "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")


def _midnight(day: str | None) -> str | None:
    return f"{day[:10]}T00:00:00Z" if day else None


def event_times(r: dict) -> dict:
    """Contract 2.1 event fields: when what the item describes began and ended, as its source dates it.

    IFRC: the appeal's start and its scheduled end. WHO: the notice's date, because Relief keeps no notice text and
    the title gives no onset. HAPI: the plan's period. Food prices: the start of the latest month, no end (the prices
    stand until WFP's next month). ReliefWeb: the disaster's event date (its created date if it
    has none), no end; a country item is the 7-day count window, to the second."""
    lane = r["lane"]
    if lane == "reliefweb" and r.get("record") == "country":
        week = (r.get("window") or {}).get("week") or (None, None)
        start, end = _utc(week[0]), _utc(week[1])
        return {"event_start": start, "event_end": end} if start and end else {}
    start, end = {"ifrc": (r.get("start_date"), r.get("end_date")),
                  "who": (r.get("published_day"), None),
                  "hapi": (r.get("period_start"), r.get("period_end")),
                  "reliefweb": (r.get("event_day") or r.get("created_day"), None),
                  "foodprices": (r.get("period_start"), None),
                  "severity": (r.get("period_start"), None),
                  "ecdc": (r.get("first_update_day") if r.get("first_update_complete") else None, None)}[lane]
    if not start:
        return {}
    out = {"event_start": _midnight(start), "event_time_precision": "day"}
    if end and end[:10] >= start[:10]:
        out["event_end"] = _midnight(end)
    return out


# The event ladder (kit 0.6.13, docs/event-ladder.md). An IFRC appeal or DREF allocation is the IFRC's own record of
# what it launched, and a Disease Outbreak News notice is a notice WHO publishes: each is an official source within its
# own remit, so the item is verified on basis official from the day the issuer dates it. ReliefWeb's disaster records
# index other publishers' reports (an aggregator is not an origin) and its counts and HAPI's plan figures are
# measurements, so those items are outside the ladder and carry no corroboration member.
LADDER_LANES = ("ifrc", "who")


def corroboration(lane: str, r: dict, generated: str) -> dict | None:
    """The item's `corroboration` member: verified on the issuer's own report for IFRC and WHO, else None.

    first_reported_at and verified_at are the issuer's own date for the report, to the day (midnight UTC): the
    appeal's start date, or the notice's publication date. Never after the feed's generation time."""
    if lane not in LADDER_LANES:
        return None
    at = _midnight(r.get("start_date") if lane == "ifrc" else r.get("published_day")) or generated
    at = min(at, generated)
    return {"state": "verified", "basis": "official", "origins": 1, "official": SOURCES[lane]["id"],
            "geolocation": None, "first_reported_at": at, "confirmed_at": None, "verified_at": at,
            "rule": ladder.rule()}


def signal(lane: str, r: dict, hit: dict) -> dict:
    """The one number an anomaly's tier rests on. Tail probabilities stay in the item's own fields: `exceedance` is a
    share of the subject's baseline readings, which these counts do not have."""
    if hit["indicator"] == "RL-IND-1":
        pc = r["place_context"]
        if pc.get("emergencies_last_90_days") is None:  # a record from a run before relief-0.5
            return {"name": "ifrc_appeals_started_90d", "value": pc["appeals_last_90_days"], "unit": "appeals",
                    "expected": pc["mean_per_90_days"], "tail": "high"}
        return {"name": "ifrc_emergencies_first_appeal_90d", "value": pc["emergencies_last_90_days"],
                "unit": "emergencies", "expected": pc["mean_per_90_days"], "tail": "high"}
    if hit["indicator"] == "RL-IND-2":
        return {"name": "who_notices_naming_country_prior_730d", "value": 0, "unit": "notices", "tail": "low"}
    if hit["indicator"] == "RL-IND-5":
        return {"name": "food_price_change_month_on_month", "value": r["food_prices"]["change"], "unit": "share",
                "tail": "high"}
    if hit["indicator"] == "RL-IND-6":
        sv = r["severity"]
        return {"name": "inform_severity_index", "value": sv["score"], "unit": "index (1-10)",
                "expected": sv["past_max"], "tail": "high", "baseline_n": sv["past_months"]}
    if hit["indicator"] == "RL-IND-3":
        n = r["needs"]
        return {"name": "people_in_need", "value": n["people_in_need"], "unit": "people",
                "expected": n["people_in_need_prior_year"], "tail": "high", "baseline_n": 1}
    rp = r["reports"]
    return {"name": "reliefweb_reports_7d", "value": rp["reports_last_7_days"], "unit": "reports",
            "expected": rp["mean_per_week"], "tail": "high", "baseline_n": rp["baseline_weeks"]}


def feature(r: dict, generated: str) -> dict:
    lane = r["lane"]
    src = dict(SOURCES[lane])
    src.update({"url": r["url"], "grade": "A2", "accessed_at": generated})
    iid = item_id(r["key"])
    hit = rule(lane, r, generated)
    common = {
        "contract": CONTRACT, "id": iid, "subject_id": iid, "program": PROGRAM, "kind": "observation",
        "tier": "anomaly" if hit else "routine",
        "status": "actual", "msg_type": "new", "human_review": "none", "us_person_data": "none",
        "status_class": "reported", "product_category": "current", "published_at": generated,
        "pmesii_pt": (["economic", "social"] if lane == "foodprices" else
                      ["political", "social"] if lane == "severity" else ["social"]),
        "ie_aspect": ["physical", "human"], "ascope": ["people", "events"],
        "requirement_ids": REQUIREMENT[lane], "method_version": METHOD,
        "visual": {"type": "page", "url": f"{SITE}/#{iid}"},
        **event_times(r),
    }
    if hit:
        common["baseline_ref"] = hit["baseline_ref"]
        common["signal"] = signal(lane, r, hit)
    if lane == "ifrc":
        src["title"] = f"{r['appeal_type']} {r['code']}: {r['name']}"
        props = {**common,
                 "title": f"{r['appeal_type']}: {r['name']}",
                 "summary": ifrc_summary(r, generated),
                 "data_as_of": _utc(r.get("updated_at")) or f"{r['start_date']}T00:00:00Z",
                 "countries": ifrc_countries(r),
                 "precision_class": "country" if ifrc_countries(r) else "none",
                 "coverage_fraction": 1.0,
                 "sources": [src],
                 "appeal": {k: r.get(k) for k in (
                     "appeal_id", "code", "appeal_type", "hazard", "status", "start_date", "end_date",
                     "past_end_date", "amount_requested_chf", "amount_funded_chf", "funded_share", "people_targeted",
                     "emergency_id", "emergency_name", "ifrc_severity", "region")},
                 "place_context": r.get("place_context")}
        props["appeal"]["regional"] = bool(r.get("regional"))
        props["appeal"]["anticipatory"] = bool(r.get("anticipatory"))
        if r.get("country_from_code"):
            props["appeal"]["country_from_code"] = True
            props["appeal"]["recorded_country"] = r.get("recorded_country")   # GO's country field, or None
        if r.get("regional"):
            props["appeal"]["recorded_country"] = r["country"]   # GO's country field, as given
            props["appeal"]["office"] = r.get("office")
        if not _utc(r.get("updated_at")):
            props["data_as_of_precision"] = "day"
        geom = _geometry(ifrc_countries(r))
    elif lane == "hapi":
        fs = r.get("funding_source") or {}
        src.update({"title": f"FTS: {r['appeal_code']} {r['appeal_name']}", "url": r["url"]})
        if fs.get("licence"):
            src["licence"] = f"{fs['licence']} (HDX dataset {fs.get('dataset')}): credit OCHA FTS, link the licence, " \
                             "say what was changed"
        sources = [src]
        n = r.get("needs")
        if n:
            ns = dict(NEEDS_SOURCE)
            ns.update({"url": (n.get("source") or {}).get("url"), "grade": "A2", "accessed_at": generated,
                       "title": f"HPC needs, {_name(r['country'])} {n['year']}"})
            sources.append(ns)
        props = {**common,
                 "title": hapi_title(r),
                 "summary": hapi_summary(r),
                 "data_as_of": _utc(fs.get("updated")) or f"{r['period_start']}T00:00:00Z",
                 "countries": [r["country"]],
                 "precision_class": "country",
                 "coverage_fraction": 1.0,
                 "sources": sources,
                 "plan": {k: r.get(k) for k in ("appeal_code", "appeal_name", "appeal_type", "year", "period_start",
                                                "period_end", "requirements_usd", "funding_usd", "funded_share",
                                                "prior_year_plan")} | ({k: True for k in ("carried", "successor_listed") if r.get(k)}),
                 "needs": {k: v for k, v in n.items() if k != "source"} if n else None}
        if not _utc(fs.get("updated")):
            props["data_as_of_precision"] = "day"
        geom = _geometry([r["country"]])
    elif lane == "foodprices":
        fs = r.get("source") or {}
        src.update({"title": f"WFP food prices, {_name(r['country'])} {r['food_prices']['month']}"})
        if fs.get("licence"):
            src["licence"] = f"{fs['licence']} (HDX dataset {fs.get('dataset')}): credit WFP, link the licence, " \
                             "say what was changed; Relief publishes its own national medians and changes"
        props = {**common,
                 "title": fp_title(r),
                 "summary": fp_summary(r),
                 "data_as_of": _utc(fs.get("updated")) or f"{r['period_end'] or r['period_start']}T00:00:00Z",
                 "countries": [r["country"]],
                 "precision_class": "country",
                 "coverage_fraction": 1.0,
                 "status_class": "assessed",   # Relief's own medians of WFP's prices
                 "sources": [src],
                 "food_prices": {**r["food_prices"], "level": ind5(r["food_prices"])}}
        if not _utc(fs.get("updated")):
            props["data_as_of_precision"] = "day"
        geom = _geometry([r["country"]])
    elif lane == "severity":
        fs = r.get("source") or {}
        src.update({"title": f"INFORM Severity Index, {_name(r['country'])} {r['severity']['month']}"})
        props = {**common,
                 "title": sev_title(r),
                 "summary": sev_summary(r),
                 "data_as_of": _utc(fs.get("updated")) or f"{r['period_start']}T00:00:00Z",
                 "countries": [r["country"]],
                 "precision_class": "country",
                 "coverage_fraction": 1.0,
                 "sources": [src],
                 "crisis": r.get("crisis"),
                 "severity": r["severity"]}
        if not _utc(fs.get("updated")):
            props["data_as_of_precision"] = "day"
        geom = _geometry([r["country"]])
    elif lane == "ecdc":
        src["title"] = r["title"]
        src["published_at"] = f"{r['latest_update_day']}T00:00:00Z"
        props = {**common,
                 "title": ecdc_title(r),
                 "summary": ecdc_summary(r),
                 "data_as_of": f"{r['latest_update_day']}T00:00:00Z",
                 "data_as_of_precision": "day",
                 "countries": r["countries"],
                 "precision_class": "country" if r["countries"] else "none",
                 "coverage_fraction": 1.0 if r["place_parsed"] else 0.0,
                 "sources": [src],
                 "ecdc_event": {k: r.get(k) for k in ("event_id", "disease", "place", "regions", "place_unread",
                                                      "status", "event_type", "latest_update_day",
                                                      "first_update_day", "first_update_complete", "updates")}}
        if r.get("who_match"):
            props["ecdc_event"]["who_notices"] = r["who_match"]
        geom = _geometry(r["countries"])
    elif lane == "reliefweb":
        src["title"] = rw_title(r)
        props = {**common,
                 "title": rw_title(r),
                 "summary": rw_summary(r),
                 "data_as_of": generated if r.get("record") == "country" else (r.get("changed_at") or generated),
                 "countries": r["countries"],
                 "precision_class": "country" if r["countries"] else "none",
                 "coverage_fraction": 1.0,
                 "sources": [src],
                 "reports": r["reports"]}
        if r.get("record") == "country":
            props["status_class"] = "assessed"   # Relief's own count of ReliefWeb's posts
            props["reporting"] = {"country": r["country"], "window": r.get("window")}
        else:
            props["disaster"] = {k: r.get(k) for k in ("disaster_id", "glide", "status", "hazard", "hazard_code",
                                                       "types", "event_day", "created_day")}
        geom = _geometry(r["countries"])
    else:
        src["title"] = r["title"]
        src["published_at"] = f"{r['published_day']}T00:00:00Z"
        props = {**common,
                 "title": f"WHO outbreak notice: {r['title']}",
                 "summary": who_summary(r),
                 "data_as_of": f"{r['published_day']}T00:00:00Z",
                 "data_as_of_precision": "day",
                 "countries": r["countries"],
                 "precision_class": "country" if r["countries"] else "none",
                 "coverage_fraction": 1.0 if r["place_parsed"] else 0.0,
                 "sources": [src],
                 "notice": {k: r.get(k) for k in ("don_id", "disease", "place", "regions", "place_unread",
                                                  "prior_notices_730_days")}}
        if r.get("ecdc_match"):
            props["notice"]["ecdc_events"] = r["ecdc_match"]
        geom = _geometry(r["countries"])
    if props["data_as_of"] > generated:   # a source clock ahead of ours; contract 2.1: never after publication
        props["data_as_of"] = generated
        props.pop("data_as_of_precision", None)
    corr = corroboration(lane, r, generated)
    if corr:
        props["corroboration"] = corr
    return {"type": "Feature", "geometry": geom, "properties": props}


def _day_only(ts: str | None) -> str | None:
    return ts[:10] if ts else None


def error_text(error: str) -> str:
    """A failed source's recorded error in plain words, for the page. The feed's health record keeps the original."""
    code = re.search(r"HTTP Error (\d{3})", error)
    if code:
        n = int(code.group(1))
        if n == 429:
            return "the publisher's server asked for fewer requests"
        if n in (401, 403):
            return "the publisher's server refused the request"
        if n in (404, 410):
            return "the publisher's address was not found"
        return "the publisher's server returned an error"
    if re.search(r"(?i)time(d )?out", error):
        return "the publisher's server did not answer in time"
    if "is not set" in error:
        return "the access key for this source was not available"
    if error.startswith(("URLError", "ConnectionError", "ConnectionResetError", "RemoteDisconnected", "OSError",
                         "SSLError", "IncompleteRead")):
        return "the publisher's server could not be reached"
    return "the publisher's reply was not in the expected form"


def health(lanes: dict, records: list[dict], extra: dict | None = None) -> dict:
    """Per-source health, keyed by the source id the items carry (the key the kit's history log and COP read),
    in Cordon's, Headwind's and Undertow's shape. State is "up" when the lane was read on its last run and
    "failing" when not; its last good items stay in the feed."""
    newest: dict[str, str] = {}
    for r in records:
        d = {"ifrc": lambda: r.get("start_date"), "who": lambda: r.get("published_day"),
             "hapi": lambda: _day_only((r.get("funding_source") or {}).get("updated")),
             "reliefweb": lambda: _day_only(r.get("changed_at")),
             "foodprices": lambda: _day_only((r.get("source") or {}).get("updated")),
             "severity": lambda: _day_only((r.get("source") or {}).get("updated")),
             "ecdc": lambda: r.get("latest_update_day")}[r["lane"]]()
        if d and d > newest.get(r["lane"], ""):
            newest[r["lane"]] = d
    out = {}
    for lane, src in SOURCES.items():
        st = lanes.get(lane) or {}
        ok, failed = st.get("status") == "ok", st.get("status") == "failed"
        n = st.get("items") or 0
        if ok:
            detail = f"{n} items" + (" (last good copy, not read on this run)" if st.get("from_previous") else "")
        elif failed:
            detail = (f"not read; {n} items from the last good copy" if st.get("from_previous")
                      else "not read; no earlier copy, so no items")
        else:
            detail = "not run yet"
        covers = ((extra or {}).get(lane) or {}).get("coverage")
        if covers and (ok or st.get("from_previous")):
            detail += f"; covers {covers}"
        out[src["id"]] = {
            "state": "up" if ok else "failing",
            "last_ok": st.get("fetched_at"),
            "last_error": st.get("error") if failed else None,
            "failures": int(st.get("failures") or 0) if (ok or failed) else 0,
            "checked_at": st.get("failed_at") if failed else st.get("fetched_at"),
            "detail": detail,
            "lane": lane,
            "data_as_of": f"{newest[lane]}T00:00:00Z" if lane in newest else None,
        }
    return out


def build_feed(records: list[dict], generated: str, health_record: dict | None = None) -> dict:
    records = [dict(r) for r in records]
    join_outbreaks(records)
    feats = [feature(r, generated) for r in records]
    feats.sort(key=lambda f: (f["properties"]["data_as_of"], f["properties"]["id"]), reverse=True)
    doc = {
        "type": "FeatureCollection",
        "contract": CONTRACT,
        "contract_rev": CONTRACT_REV,
        "kit": KIT_VERSION,
        "program": PROGRAM,
        "generated_at": generated,
        "method_version": METHOD,
        "licence": ("Relief's own text: CC BY 4.0 (The Intelligence Company). Each item keeps its source's "
                    "terms: IFRC GO, non-commercial use with credit, no bulk redistribution; WHO, extracts for "
                    "research with acknowledgement, title, date and link only; OCHA FTS and OCHA HPC via HDX HAPI, "
                    "CC BY-IGO 3.0 (https://creativecommons.org/licenses/by/3.0/igo/), amounts and counts as "
                    "published, with Relief's shares and changes added; WFP market prices via HDX HAPI, CC BY-IGO "
                    "3.0, Relief's national medians and month-on-month changes, not the market prices; INFORM Severity "
                    "Index (ACAPS for INFORM) via HDX, CC BY 4.0 (https://creativecommons.org/licenses/by/4.0/), "
                    "scores as published, with the year before's highest added; ECDC public health events, CC BY 4.0, "
                    "title, status, dates and link only, no entry text; ReliefWeb, counts, ids, dates and "
                    "links only."),
        "attribution": ("Relief, The Intelligence Company. Sources: IFRC GO "
                        "(International Federation of Red Cross and Red Crescent Societies); WHO Disease Outbreak "
                        "News (World Health Organization); OCHA Financial Tracking Service and OCHA Humanitarian "
                        "Programme Cycle, and WFP market monitoring, via the HDX Humanitarian API (OCHA Centre for "
                        "Humanitarian Data); INFORM Severity Index (INFORM; ACAPS, European Commission JRC), via "
                        "HDX; European Centre for Disease Prevention and Control (ECDC); ReliefWeb (OCHA)."),
        "language_key": LANGUAGE_KEY,
        "note": ("Measurements and publishers' reports only: no probability, no warning. Tier anomaly marks a "
                 "count unusual for that place against its own past (RL-IND-1 to RL-IND-4), a sharp monthly rise in food prices (RL-IND-5) or a country's INFORM Severity score above its past year (RL-IND-6), not a warning. IFRC appeals show where the "
                 "Red Cross and Red Crescent asked for money, not every place in need: crises led by the ICRC, the "
                 "UN or governments may have no IFRC appeal."),
    }
    if health_record is not None:
        doc["health"] = health_record
    doc["features"] = feats
    return doc
