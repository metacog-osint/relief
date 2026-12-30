"""Everything marked unusual in one collection, as one list for the page's first tab and its "Today's reading".

Each entry is one feed item that meets a rule in relief/feed.py: when, where, what was measured in a sentence, and
whose record it is. It states the measurement and nothing about cause.
"""
from __future__ import annotations

from . import feed

SECTION = {"RL-IND-1": "sec-appeals", "RL-IND-2": "sec-outbreaks", "RL-IND-3": "sec-plans", "RL-IND-4": "sec-disasters",
           "RL-IND-5": "sec-food", "RL-IND-6": "sec-severity"}
SOURCE = {"ifrc": "IFRC", "who": "WHO", "hapi": "OCHA", "reliefweb": "ReliefWeb", "foodprices": "WFP", "severity": "ACAPS"}


def _names(ccs: list[str], most: int = 99) -> str:
    """Country names as a phrase, the ones after `most` counted (never "and 1 more")."""
    names = [feed._name(c) for c in ccs]  # noqa: SLF001
    if len(names) > most + 1:
        names = names[:most] + [f"{len(names) - most} more countries"]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def rise(sv: dict) -> str:
    """The size of an INFORM Severity rise beside ACAPS's own trend, which is often "stable" when the rise is 0.1."""
    trend = f", ACAPS trend {sv['trend'].lower()}" if sv.get("trend") else ""
    return f"up {sv['score'] - sv['past_max']:.1f}{trend}"


def _entry(r: dict, hit: dict, generated: str) -> tuple[list[str], str | None, str]:
    """(countries, day of the publisher's record, what was measured)."""
    ind = hit["indicator"]
    if ind == "RL-IND-1":
        pc = r["place_context"]
        return [r["country"]], r["start_date"], (
            f"IFRC opened appeals for {feed.ind1_count(pc)} new emergencies here in 90 days, against an average of "
            f"{pc['mean_per_90_days']:.2f}.")
    if ind == "RL-IND-2":
        return hit["countries"], r["published_day"], (
            f"WHO's notice on {r['disease']} is its first to name {_names(hit['countries'])} in two years.")
    if ind == "RL-IND-3":
        n = r["needs"]
        return [r["country"]], ((n.get("source") or {}).get("updated") or "")[:10] or None, (
            f"The UN-coordinated plan counts {n['people_in_need']:,} people in need, "
            f"{n['people_in_need'] / n['people_in_need_prior_year'] - 1:.0%} more than the plan for the year before.")
    if ind == "RL-IND-4":
        rp = r["reports"]
        on = f"on this disaster ({(r.get('hazard') or 'type not stated').lower()})" if r.get("record") == "disaster" \
            else "on this country"
        return r["countries"], generated[:10], (
            f"ReliefWeb posted {rp['reports_last_7_days']} reports {on} in 7 days, against an average of "
            f"{rp['mean_per_week']:.1f} a week.")
    updated = ((r.get("source") or {}).get("updated") or "")[:10] or None
    if ind == "RL-IND-5":
        fp = r["food_prices"]
        return [r["country"]], updated, (
            f"Retail food prices rose by a median of {fp['change']:.0%} in {feed._month_text(fp['month'])}."  # noqa: SLF001
            + (" A rise this large can come from a change of unit in WFP's file." if fp["change"] > 1 else ""))
    sv = r["severity"]
    return [r["country"]], sv.get("last_updated") or updated, (
        f"The INFORM Severity score is {sv['score']:.1f}, above the past year's highest of {sv['past_max']:.1f} "
        f"({rise(sv)}).")


def build(records: list[dict], generated: str) -> list[dict]:
    """Every marked feed item, newest record first. `records` leaves out appeals past their end date, as the feed does."""
    out = []
    for r in records:
        hit = feed.rule(r["lane"], r, generated)
        if not hit:
            continue
        ccs, day, what = _entry(r, hit, generated)
        out.append({"id": feed.item_id(r["key"]), "indicator": hit["indicator"], "countries": ccs, "day": day,
                    "what": what, "source": SOURCE[r["lane"]], "url": r["url"], "section": SECTION[hit["indicator"]],
                    # a country's report count has no row of its own on the page
                    "row": r.get("record") != "country"})
    out.sort(key=lambda m: (m["day"] or "", m["id"]), reverse=True)
    return out


def reading(marks: list[dict], generated: str, most: int = 5) -> list[dict]:
    """"Today's reading": one sentence per rule that was met, each naming its countries and linking to its section.
    WHO's notices count for 90 days here; the list keeps all twelve months."""
    recent = feed.recent_from(generated)
    out = []
    for ind, section, text in (
            ("RL-IND-1", "sec-unusual", "IFRC opened appeals for more new emergencies than usual in {}."),
            ("RL-IND-2", "sec-outbreaks", "In the last 90 days, WHO's outbreak notices named {} for the first time in two years."),
            ("RL-IND-3", "sec-plans", "UN-coordinated plans count at least 25% more people in need than a year before in {}."),
            ("RL-IND-4", "sec-disasters", "ReliefWeb is reporting far more than its own average on {}."),
            ("RL-IND-6", "sec-severity", "The INFORM Severity score is above the past year's highest in {}."),
            ("RL-IND-5", "sec-food", "Retail food prices rose at least 10% in a month in {}.")):
        ccs: list[str] = []
        for m in marks:
            if m["indicator"] == ind and not (ind == "RL-IND-2" and (m["day"] or "") < recent):
                ccs += [c for c in m["countries"] if c not in ccs]
        if ccs:
            out.append({"section": section, "text": text.format(_names(ccs, most))})
        elif ind == "RL-IND-1":
            out.append({"section": section, "text": "No country has more new IFRC emergencies than usual."})
    return out
