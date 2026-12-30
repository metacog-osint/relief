"""How often Relief's rules mark something, against how often chance alone would: the figures on the validation page.

Counts only. The IFRC back-test reads every appeal in IFRC GO, and only its totals are kept (IFRC's terms: no copy of
the data bank). The other two read Relief's own archives in history/. tools/validate.py runs all three.
"""
from __future__ import annotations

import statistics
from datetime import date, timedelta

from . import feed, ifrc, reliefweb, who_don

BUSY_MEAN = 5          # RL-IND-4's spread is measured on subjects that average at least this many reports a week
FIRST_QUARTER = date(2015, 3, 31)


# -- RL-IND-1 ----------------------------------------------------------------------------------------------------

def quarter_ends(first: date, last: date) -> list[date]:
    out, d = [], first
    while d <= last:
        out.append(d)
        nxt = d + timedelta(days=1)                       # the first day of the next quarter
        y, m = (nxt.year, nxt.month + 3) if nxt.month < 10 else (nxt.year + 1, 1)
        d = date(y, m, 1) - timedelta(days=1)
    return out


def chance_of_flag(tail, mean: float, least: int, p: float) -> float:
    """The chance that a count drawn at its own past average meets the rule: the tail at the lowest count that does.
    It treats the average as exact."""
    if mean <= 0:
        return 0.0
    k = least
    while round(tail(k, mean), 4) >= p:
        k += 1
    return tail(k, mean)


def appeals_backtest(records: list[dict], last: date, first: date = FIRST_QUARTER) -> dict:
    """RL-IND-1 at every quarter end, on IFRC's records as they stand now, with the code that publishes it."""
    ends = quarter_ends(first, last)
    cases = flags = 0
    expected = 0.0
    for d in ends:
        ctx = ifrc.place_context([r for r in records if r["start_date"] and r["start_date"] <= d.isoformat()], d)
        cases += len(ctx)
        for pc in ctx.values():
            flags += feed.ind1(pc, d.isoformat(), feed.recent_from(d.isoformat()))
            expected += chance_of_flag(ifrc.poisson_tail, pc["emergencies_in_baseline"] / _periods(d), feed.IND1_MIN,
                                       feed.IND1_P)
    return {"quarter_ends": len(ends), "first": ends[0].isoformat(), "last": ends[-1].isoformat(),
            "country_quarters": cases, "flags": flags, "expected_by_chance": round(expected, 1)}


def _periods(d: date) -> float:
    return (d - timedelta(days=ifrc.RECENT_DAYS) - ifrc.baseline_start(d)).days / ifrc.RECENT_DAYS


# -- RL-IND-2 ----------------------------------------------------------------------------------------------------

def notices_rate(records: list[dict], last: date) -> dict:
    """RL-IND-2 over every archived WHO notice that names a country and has two full years of notices before it."""
    recs = [r for r in records if r["published_day"] and r["published_day"] <= last.isoformat()
            and not who_don.ACTIVITY_REPORT.search(r["title"])]
    oldest = min(r["published_day"] for r in recs)
    judged = met = 0
    for r in recs:
        back = (date.fromisoformat(r["published_day"]) - timedelta(days=who_don.LOOKBACK_DAYS)).isoformat()
        if back < oldest or not r["countries"]:
            continue
        judged += 1
        met += any(not any(o is not r and cc in o["countries"] and back <= o["published_day"] < r["published_day"]
                           for o in recs) for cc in r["countries"])
    return {"archive_from": oldest, "last": last.isoformat(), "notices": judged, "met": met}


# -- RL-IND-4 ----------------------------------------------------------------------------------------------------

def separate_weeks(weeks: list[dict], through: str) -> list[dict]:
    """The archived weeks up to `through` (an ISO week id) whose 7-day windows do not overlap, first line per week."""
    out, seen, end = [], set(), ""
    for w in sorted(weeks, key=lambda w: w["seen_at"]):
        frm, to = (t[:10] for t in w["record"]["window"]["week"])
        if w["id"] in seen or w["id"] > through or frm < end:
            continue
        seen.add(w["id"])
        out.append(w)
        end = to
    return out


def pairs(weeks: list[dict], kind: str) -> list[tuple[int, float]]:
    """(reports in the week, mean per week over the 12 before) for each country or disaster in each week."""
    return [(x["reports_last_7_days"], x["reports_in_baseline"] / w["record"]["baseline_weeks"])
            for w in weeks for x in w["record"][kind]]


def spread(cells: list[tuple[int, float]]) -> float:
    """How many times wider than a Poisson count the weekly counts are: squared distance from the average, summed,
    over the sum of the averages. 1 is Poisson; the wobble of a 12-week average itself is included."""
    busy = [(k, m) for k, m in cells if m >= BUSY_MEAN]
    return sum((k - m) ** 2 for k, m in busy) / sum(m for _, m in busy)


def reports_check(weeks: list[dict], through: str) -> dict:
    wk = separate_weeks(weeks, through)
    out = {"weeks": [w["id"] for w in wk]}
    for kind in ("countries", "disasters"):
        cells = pairs(wk, kind)
        got = {"cases": len(cells), "busy_cases": sum(m >= BUSY_MEAN for _, m in cells), "spread": round(spread(cells), 2)}
        for name, tail in (("poisson", ifrc.poisson_tail), ("burst", reliefweb.burst_tail)):
            got[name] = {"flags": sum(k >= feed.IND4_MIN and round(tail(k, m), 4) < feed.IND4_P for k, m in cells),
                         "expected_by_chance": round(sum(chance_of_flag(tail, m, feed.IND4_MIN, feed.IND4_P)
                                                         for _, m in cells), 1)}
        out[kind] = got
    cells = [pairs([w], "countries") for w in wk]
    out["spread_leaving_one_week_out"] = [round(f(spread([c for j, cs in enumerate(cells) if j != i for c in cs])
                                                  for i in range(len(cells))), 2) for f in (min, max)]
    by: dict[str, list[int]] = {}
    for w in wk:
        for x in w["record"]["countries"]:
            by.setdefault(x["country"], []).append(x["reports_last_7_days"])
    ratios = [statistics.variance(v) / statistics.mean(v) for v in by.values()
              if len(v) == len(wk) and statistics.mean(v) >= BUSY_MEAN]
    out["variance_over_mean"] = {"countries": len(ratios), "median": round(statistics.median(ratios), 1)}
    return out
