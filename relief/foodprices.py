"""WFP market food prices through HDX HAPI: how much retail food prices in each country moved in its latest month.

Read from HDX HAPI `food-security-nutrition-poverty/food-prices-market-monitor` (WFP's market monitoring, HDX
dataset global-wfp-food-prices, CC BY-IGO 3.0): Retail prices flagged `actual`, from the first day of the month
four months before the current one. The app identifier goes in a header, never in a URL (as in hapi.py).

The measurement, for each country:
- A series is one commodity in one unit and currency (WFP's commodity code, unit and currency code), Retail.
- Each country's latest pair of consecutive months is used, not one month for every country, because WFP's
  monthly figures arrive at different times country by country.
- For each series with prices in both months, the national price is the median across the markets priced in both
  months (the same markets, so a market joining or leaving does not move the figure). The series' change is this
  month's national price over last month's, minus one.
- The country's change is the median of its series' changes, and needs at least MIN_SERIES series.
- A median of HOLD_RATIO times the month before or more, or that far down, is held back: the item stays and says so,
  with no change and no level, because it marks a new unit or currency in the file, not a price (see hold).
WFP's national-average rows are left out: the markets are read directly. Most are at admin level 0, but WFP also names
some as a market in a district ("Ankara (national average)"), so the market's name is tested too. A country with no other
rows gets no item and is listed in `extra.national_average_only`. Prices are in local currency, as WFP reports them, so a fall in the currency shows as a rise in prices.

A month is WFP's reference month (`reference_period_start`); some countries' months run from the 15th to the 14th.
The thresholds (RL-IND-5, HDX Signals' rule for WFP market prices) are in feed.py.
"""
from __future__ import annotations

import statistics
from collections import defaultdict
from datetime import date

from . import iso

DATASET = "global-wfp-food-prices"
URL = ("https://hapi.humdata.org/api/v2/food-security-nutrition-poverty/food-prices-market-monitor"
       "?output_format=json&limit=10000&offset={offset}&start_date={start}&price_type=Retail&price_flag=actual")
RESOURCE_URL = ("https://hapi.humdata.org/api/v2/metadata/resource?output_format=json&limit=10&offset=0"
                "&resource_hdx_id={id}")
# As read from HDX's package_show on 23 Dec 2026, used only when HDX's catalogue cannot be read.
RECORDED_LICENCE = "cc-by-igo"
MONTHS_BACK = 4      # the read starts on the first day of the month this many months before the current one
MIN_SERIES = 3       # a country needs at least this many series priced in both months
TOP = 3              # the largest rises kept on each record
HOLD_RATIO = 5.0     # a country's median at least this many times the month before, or under its inverse, is held back
MIN_ROWS = 200       # fewer rows than this in a read means HAPI's reply is wrong (about 97,000 in Dec 2026)


def start_day(today: date) -> str:
    m = today.year * 12 + (today.month - 1) - MONTHS_BACK
    return f"{m // 12:04d}-{m % 12 + 1:02d}-01"


def _mi(month: str) -> int:
    return int(month[:4]) * 12 + int(month[5:7])


def is_national_average(r: dict) -> bool:
    return r.get("admin_level") == 0 or "national average" in (r.get("market_name") or "").casefold()


def national_average_only(rows: list[dict]) -> list[str]:
    """alpha-2 codes of the countries whose retail prices in this read are all WFP's national averages."""
    avg, markets = set(), set()
    for r in rows:
        if r.get("price_type") == "Retail" and r.get("price_flag") == "actual":
            (avg if is_national_average(r) else markets).add(iso.a2(r.get("location_code")))
    return sorted(avg - markets - {None})


def measure(rows: list[dict]) -> dict[str, dict]:
    """alpha-2 -> the country's latest month pair and its series' changes (no licence or source applied)."""
    # (country, commodity, unit, currency) -> month -> market -> price; plus names and periods
    p: dict[tuple, dict[str, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    names: dict[tuple, str] = {}
    periods: dict[tuple[str, str], list[str]] = defaultdict(list)
    resources: dict[str, set] = defaultdict(set)
    for r in rows:
        if is_national_average(r) or r.get("price_type") != "Retail" or r.get("price_flag") != "actual":
            continue
        cc, month, price = iso.a2(r.get("location_code")), (r.get("reference_period_start") or "")[:7], r.get("price")
        mk = r.get("market_code") or r.get("market_name")
        if not cc or len(month) != 7 or not mk or not isinstance(price, (int, float)) or price <= 0:
            continue
        k = (cc, r.get("commodity_code"), r.get("unit"), r.get("currency_code"))
        p[k][month][str(mk)] = float(price)
        names[k] = r.get("commodity_name") or str(r.get("commodity_code"))
        periods[(cc, month)] += [(r.get("reference_period_start") or "")[:10], (r.get("reference_period_end") or "")[:10]]
        if r.get("resource_hdx_id"):
            resources[cc].add(r["resource_hdx_id"])
    # country -> month -> [series change]
    by_c: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for k, months in p.items():
        ms = sorted(months)
        for a, b in zip(ms, ms[1:]):
            if _mi(b) - _mi(a) != 1:
                continue
            both = sorted(set(months[a]) & set(months[b]))
            if not both:
                continue
            pa = statistics.median(months[a][m] for m in both)
            pb = statistics.median(months[b][m] for m in both)
            by_c[k[0]][b].append({"commodity": names[k], "unit": k[2], "currency": k[3], "markets": len(both),
                                  "change": round(pb / pa - 1, 4)})
    out = {}
    for cc, months in by_c.items():
        ok = [m for m, ch in months.items() if len(ch) >= MIN_SERIES]
        if not ok:
            continue
        month = max(ok)
        ch = months[month]
        y, mo = int(month[:4]), int(month[5:7])
        prior = f"{y - 1:04d}-12" if mo == 1 else f"{y:04d}-{mo - 1:02d}"
        per = [d for d in periods[(cc, month)] if d]
        out[cc] = {"month": month, "prior_month": prior, "series": ch,
                   "period_start": min(per) if per else None, "period_end": max(per) if per else None,
                   "resources": sorted(resources[cc])}
    return out


def hold(fp: dict) -> dict:
    """The record's `food_prices`, with its change held back when the median food moved by HOLD_RATIO or more.

    From Aug 2025 to Nov 2026 WFP's file gave 691 country-months. In 690 of them the median food cost 0.69 to 1.28
    times the month before; in the other, 13 of Mauritania's 14 foods cost 9 to 12 times as much. The test is on the
    country's median and never on one food, because a single food can fall or rise that far for real. It works in both
    directions, so a later correction in the file is not published as a collapse in prices. Safe to apply twice."""
    ch = fp.get("change")
    if not isinstance(ch, (int, float)) or 1 / HOLD_RATIO < 1 + ch < HOLD_RATIO:
        return fp
    return {**fp, "change": None, "series_rising": None, "series_falling": None, "largest_rises": [],
            "held": {"median_ratio": round(1 + ch, 4), "limit_ratio": HOLD_RATIO}}


def build(rows: list[dict], resources: list[dict], licences: dict[str, str]) -> tuple[list[dict], dict]:
    """(published records, extra). A country is published only when its rows' dataset licence is open."""
    from .hapi import HDX_DATASET, OPEN_LICENCES
    res = {r["resource_hdx_id"]: r for r in resources if r.get("resource_hdx_id")}
    out, held = [], {"licence": 0}
    for cc, m in sorted(measure(rows).items()):
        metas = [res.get(x) or {} for x in m["resources"]]
        stubs = {x.get("dataset_hdx_stub") for x in metas}
        lics = {licences.get(s or "") for s in stubs}
        if not metas or None in stubs or len(lics) != 1 or not OPEN_LICENCES.get(next(iter(lics)) or ""):
            held["licence"] += 1
            continue
        lic = next(iter(lics))
        stub = sorted(s for s in stubs if s)[0]
        ser = m["series"]
        change = round(statistics.median(s["change"] for s in ser), 4)
        top = sorted(ser, key=lambda s: (-s["change"], s["commodity"]))[:TOP]
        out.append({
            "key": f"fp:{cc}",
            "lane": "foodprices",
            "country": cc,
            "food_prices": hold({
                "month": m["month"], "prior_month": m["prior_month"], "change": change,
                "series": len(ser), "series_rising": sum(1 for s in ser if s["change"] > 0),
                "series_falling": sum(1 for s in ser if s["change"] < 0),
                "markets": max(s["markets"] for s in ser),
                "currencies": sorted({s["currency"] for s in ser if s["currency"]}),
                "largest_rises": top,
            }),
            "period_start": m["period_start"],
            "period_end": m["period_end"],
            "source": {"dataset": stub, "dataset_title": metas[0].get("dataset_hdx_title"),
                       "provider": metas[0].get("dataset_hdx_provider_name"), "url": HDX_DATASET.format(stub=stub),
                       "updated": max((x.get("update_date") or "") for x in metas) or None, "licence_id": lic,
                       "licence": OPEN_LICENCES[lic]},
            "url": HDX_DATASET.format(stub=stub),
        })
    months = sorted({r["food_prices"]["month"] for r in out})
    extra = {"published": len(out), "rows_read": len(rows), "left_out": held,
             "months": {mo: sum(1 for r in out if r["food_prices"]["month"] == mo) for mo in months},
             "national_average_only": national_average_only(rows), "min_series": MIN_SERIES,
             "held_back": [r["country"] for r in out if r["food_prices"].get("held")]}
    return out, extra
