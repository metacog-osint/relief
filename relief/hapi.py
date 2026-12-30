"""HDX HAPI: the UN-coordinated humanitarian plans, what they require and how much is funded (OCHA FTS), and the
people in need and targeted that each country's plan states (OCHA HPC, from the Humanitarian Needs Overviews).

Read from HDX HAPI (hapi.humdata.org/api/v2, the Centre for Humanitarian Data). The app identifier goes in the
X-HDX-HAPI-APP-IDENTIFIER header, never in a URL, and is never recorded. HAPI asks for about one call a second.

    coordination-context/funding           OCHA FTS, dataset global-requirements-and-funding-data, CC BY-IGO
    affected-people/humanitarian-needs     OCHA HPC, dataset global-hpc-hno, CC BY-IGO (admin level 0 only)
    metadata/resource                      the HDX resources behind each row (update date, dataset link)

Each dataset's licence is read from HDX (package_show) every run, and a row is published only when its dataset's
licence is in OPEN_LICENCES. If HDX's catalogue cannot be read, the licence recorded on 18 Nov 2026 is used and the
lane says so. Not read at all: food security (IPC; its terms conflict with HDX's listing), IDPs (IOM DTM: no
redistribution) and conflict events (ACLED's own terms).

Published: one record per plan per country for the current year (FTS's "Not specified" rows, money outside any
plan, are left out), with last year's plan of the same type for that country, and, on the country's own plan, the
intersectoral people in need and targeted against last year's. Until OCHA publishes the new year's figure, a new plan
shows the year before's, with that year and marked `carried`, and no change against it (RL-IND-3 is not judged).

A country in a regional plan often has funding reported but no required amount of its own: FTS states the requirement
once, for the region, and HAPI returns no row for the region. Such a plan has no record here, because its funded share
cannot be computed. It is listed in `extra.without_amount` with the funding reported for the country, so that the page
does not say the country has no plan. The sum of the records' requirements leaves the regional amounts out.

A plan belongs to the year its period starts in. Most plans run to 31 December and the next year's reach FTS one at a
time, so a plan stays for KEEP_DAYS after its period ends, or until FTS lists the plan that follows it for the new year with a required amount (`follows`). Such a
record is marked `carried` and keeps its own year.
"""
from __future__ import annotations

import json
import re
from datetime import date, timedelta

from . import iso

API = "https://hapi.humdata.org/api/v2"
FUNDING_URL = API + "/coordination-context/funding?output_format=json&limit=10000&offset={offset}&start_date={start}"
NEEDS_URL = (API + "/affected-people/humanitarian-needs?output_format=json&limit=10000&offset={offset}"
             "&admin_level=0&sector_code=Intersectoral&start_date={start}")
RESOURCE_URL = API + "/metadata/resource?output_format=json&limit=10000&offset={offset}"
HDX_PACKAGE = "https://data.humdata.org/api/3/action/package_show?id={id}"
HDX_DATASET = "https://data.humdata.org/dataset/{stub}"  # both checked in a browser 18 Nov 2026
HEADER = "X-HDX-HAPI-APP-IDENTIFIER"
KEY_ENV = "HDX_HAPI_APP_IDENTIFIER"

# Licences that allow free public redistribution with credit (HDX's own licence list, read 18 Nov 2026).
OPEN_LICENCES = {"cc-by-igo": "CC BY-IGO 3.0", "cc-by": "CC BY 4.0", "cc-by-sa": "CC BY-SA 4.0",
                 "odc-odbl": "ODbL 1.0", "odc-by": "ODC-By 1.0", "other-pd-nr": "Public domain (CC0)"}
LICENCE_URL = {"cc-by-igo": "https://creativecommons.org/licenses/by/3.0/igo/",
               "cc-by": "https://creativecommons.org/licenses/by/4.0/",
               "cc-by-sa": "https://creativecommons.org/licenses/by-sa/4.0/"}
# As read from HDX's package_show on 18 Nov 2026, used only when HDX's catalogue cannot be read.
RECORDED_LICENCES = {"global-requirements-and-funding-data": "cc-by-igo", "global-hpc-hno": "cc-by-igo"}
COUNTRY_PLAN_ORDER = ["Humanitarian needs and response plan", "Humanitarian response plan", "Flash appeal", "Other"]
NOT_SPECIFIED = "Not specified"
KEEP_DAYS = 90   # an ended plan stays this long, unless the new year's plan of its kind is listed first


def parse(body: bytes) -> list[dict]:
    doc = json.loads(body)
    if not isinstance(doc, dict) or not isinstance(doc.get("data"), list):
        raise ValueError("HAPI reply has no data list")
    return doc["data"]


def _day(s: str | None) -> str | None:
    return s[:10] if s else None


def _year(s: str | None) -> int | None:
    return int(s[:4]) if s and s[:4].isdigit() else None


def read_from(today: date) -> str:
    """The first day of plans to ask HAPI for: the year before the oldest plan that can be shown today."""
    return f"{(today - timedelta(days=KEEP_DAYS)).year - 1}-01-01"


def _kind(p: dict) -> tuple[str, str]:
    """(country, kind of plan). OCHA's two names for a country's own response plan are one kind."""
    t = p.get("appeal_type") or "Other"
    return p["_cc"], COUNTRY_PLAN_ORDER[0] if t in COUNTRY_PLAN_ORDER[:2] else t


def _theme(p: dict) -> str:
    """A plan's name without its years: FTS keeps the name from year to year even when the code changes."""
    return " ".join(re.sub(r"\b(?:20\d\d|\d\d-\d\d)\b", " ", p.get("appeal_name") or "").split()).casefold()


def follows(new: dict, old: dict) -> bool:
    """Whether a new year's plan takes the place of one from the year before. A country's response plan follows any
    plan of its own (a flash appeal too). A flash, regional or other plan follows only its namesake, or the plan with
    the same code, because one country can have plans for several crises. RREG codes are shared between crises."""
    if new["_cc"] != old["_cc"]:
        return False
    if _kind(new)[1] == COUNTRY_PLAN_ORDER[0]:
        return "regional" not in (old.get("appeal_type") or "").lower()
    stem = [re.sub(r"\d{2}[a-z]?$", "", p["appeal_code"]) for p in (new, old)]
    return _kind(new) == _kind(old) and (bool(_theme(new)) and _theme(new) == _theme(old)
                                         or stem[0] == stem[1] != "RREG")


def _share(funded, required):
    return round(funded / required, 3) if required and funded is not None else None


def needs_by_country(rows: list[dict]) -> dict[tuple[str, int], dict]:
    """(alpha-2, year) -> {"people_in_need", "people_targeted", "resource_hdx_id"} from intersectoral rows.

    HPC states a country total with category "total" (2025 resource) or "" (2026 resource). "total" is preferred
    where both exist: in the 2025 resource "" is not always the national total (Myanmar 2025: "" 1,957,173 in need,
    "total" 19,902,649, checked 18 Nov 2026)."""
    best: dict[tuple[str, int, str], tuple[int, dict]] = {}
    for r in rows:
        if r.get("sector_code") != "Intersectoral" or r.get("admin_level") not in (0, None):
            continue
        cat = r.get("category") or ""
        if cat not in ("", "total") or r.get("population_status") not in ("INN", "TGT"):
            continue
        cc, yr = iso.a2(r.get("location_code")), _year(r.get("reference_period_start"))
        if not cc or not yr or r.get("population") is None:
            continue
        rank = 0 if cat == "total" else 1
        k = (cc, yr, r["population_status"])
        if k not in best or rank < best[k][0]:
            best[k] = (rank, r)
    out: dict[tuple[str, int], dict] = {}
    for (cc, yr, st), (_, r) in best.items():
        slot = out.setdefault((cc, yr), {"people_in_need": None, "people_targeted": None, "resource_hdx_id": None})
        slot["people_in_need" if st == "INN" else "people_targeted"] = int(r["population"])
        slot["resource_hdx_id"] = slot["resource_hdx_id"] or r.get("resource_hdx_id")
    return out


def build(funding: list[dict], needs: list[dict], resources: list[dict], licences: dict[str, str],
          today: date) -> tuple[list[dict], dict]:
    """(published records, extra). `licences` maps an HDX dataset stub to its licence id."""
    res = {r["resource_hdx_id"]: r for r in resources if r.get("resource_hdx_id")}

    def meta(rid):
        r = res.get(rid) or {}
        stub = r.get("dataset_hdx_stub")
        lic = licences.get(stub)
        return {"dataset": stub, "dataset_title": r.get("dataset_hdx_title"), "provider": r.get("dataset_hdx_provider_name"),
                "url": HDX_DATASET.format(stub=stub) if stub else None, "updated": r.get("update_date"), "licence_id": lic,
                "licence": OPEN_LICENCES.get(lic or "")}

    year = today.year
    held = {"licence": 0, "no_country": 0, "not_specified": 0, "no_requirement": 0, "ended": 0}
    by_year: dict[int, list[dict]] = {}
    unpriced: dict[int, list[dict]] = {}      # listed with no required amount for the country (or none yet)
    for f in funding:
        code = f.get("appeal_code")
        if not code or code == NOT_SPECIFIED:
            held["not_specified"] += 1
            continue
        cc = iso.a2(f.get("location_code"))
        if not cc:
            held["no_country"] += 1
            continue
        if not f.get("requirements_usd"):
            held["no_requirement"] += 1
            unpriced.setdefault(_year(f.get("reference_period_start")), []).append({**f, "_cc": cc})
            continue
        m = meta(f.get("resource_hdx_id"))
        if not m["licence"]:
            held["licence"] += 1
            continue
        yr = _year(f.get("reference_period_start"))
        by_year.setdefault(yr, []).append({**f, "_cc": cc, "_meta": m})
    nd = needs_by_country(needs)

    def prior_plan(cc, atype, year):
        cands = [p for p in by_year.get(year - 1, []) if p["_cc"] == cc and p.get("appeal_type") == atype]
        if not cands:
            return None
        p = max(cands, key=lambda p: p["requirements_usd"] or 0)
        return {"appeal_code": p["appeal_code"], "requirements_usd": round(p["requirements_usd"]),
                "funding_usd": round(p.get("funding_usd") or 0), "funded_share": _share(p.get("funding_usd") or 0,
                                                                                        p["requirements_usd"])}

    cur = list(by_year.get(year, []))
    kept_from = (today - timedelta(days=KEEP_DAYS)).isoformat()
    carried = [p for p in by_year.get(year - 1, [])
               if (_day(p.get("reference_period_end")) or "") >= kept_from
               and not any(follows(new, p) for new in by_year.get(year, []))]
    # Began last year and ended this year, more than KEEP_DAYS ago.
    held["ended"] = sum(1 for p in by_year.get(year - 1, [])
                        if f"{year}-01-01" <= (_day(p.get("reference_period_end")) or "") < kept_from)
    listed = by_year.get(year, []) + unpriced.get(year, [])
    without = unpriced.get(year, []) + [p for p in unpriced.get(year - 1, [])
                                        if (_day(p.get("reference_period_end")) or "") >= kept_from
                                        and not any(follows(new, p) for new in listed)]
    cur += carried
    # The plan that carries the country's needs: its own response plan first, then a flash appeal, never a
    # regional plan (those are a country's share of a neighbour's crisis).
    carrier: dict[str, str] = {}
    for atype in COUNTRY_PLAN_ORDER:
        for p in sorted(cur, key=lambda p: -(p["requirements_usd"] or 0)):
            if p.get("appeal_type") == atype and p["_cc"] not in carrier:
                carrier[p["_cc"]] = p["appeal_code"]
    out = []
    for p in cur:
        cc, plan_year = p["_cc"], _year(p.get("reference_period_start"))
        rec = {
            "key": f"hapi:{p['appeal_code']}:{cc}",
            "lane": "hapi",
            "appeal_code": p["appeal_code"],
            "appeal_name": (p.get("appeal_name") or "").strip(),
            "appeal_type": p.get("appeal_type") or "Other",
            "country": cc,
            "year": plan_year,
            "period_start": _day(p.get("reference_period_start")),
            "period_end": _day(p.get("reference_period_end")),
            "requirements_usd": round(p["requirements_usd"]),
            "funding_usd": round(p.get("funding_usd") or 0),
            "funded_share": _share(p.get("funding_usd") or 0, p["requirements_usd"]),
            "prior_year_plan": prior_plan(cc, p.get("appeal_type"), plan_year),
            "needs": None,
            "funding_source": p["_meta"],
            "url": p["_meta"]["url"],
        }
        if plan_year < year:
            rec["carried"] = True
            if any(follows(new, p) for new in unpriced.get(year, [])):
                rec["successor_listed"] = True
        now_n, before = nd.get((cc, plan_year)), nd.get((cc, plan_year - 1)) or {}
        needs_year = plan_year
        # A new year's plan listed before its needs figure: the year before's figure, and nothing to compare it with.
        stale = (plan_year == year and (now_n or {}).get("people_in_need") is None
                 and before.get("people_in_need") is not None)
        if stale:
            now_n, before, needs_year = before, {}, plan_year - 1
        if carrier.get(cc) == p["appeal_code"] and now_n:
            nm = meta(now_n["resource_hdx_id"])
            if nm["licence"]:
                pin, prev = now_n["people_in_need"], before.get("people_in_need")
                rec["needs"] = {
                    "year": needs_year, "people_in_need": pin, "people_targeted": now_n["people_targeted"],
                    "people_in_need_prior_year": prev, "people_targeted_prior_year": before.get("people_targeted"),
                    "people_in_need_change": round(pin / prev - 1, 3) if pin is not None and prev else None,
                    "source": nm}
                if stale:
                    rec["needs"]["carried"] = True
            else:
                held["licence"] += 1
        out.append(rec)
    out.sort(key=lambda r: (-r["requirements_usd"], r["key"]))
    without_amount = sorted(
        ({"country": p["_cc"], "appeal_code": p["appeal_code"], "appeal_name": (p.get("appeal_name") or "").strip(),
          "appeal_type": p.get("appeal_type") or "Other", "year": _year(p.get("reference_period_start")),
          "funding_usd": round(p.get("funding_usd") or 0)}
         for p in without if meta(p.get("resource_hdx_id"))["licence"]),
        key=lambda p: (p["country"], p["appeal_code"]))
    extra = {"without_amount": without_amount, "year": year, "published": len(out), "carried": len(carried),
             "plans": len({r["appeal_code"] for r in out}),
             "countries": len({r["country"] for r in out}), "with_needs": sum(1 for r in out if r["needs"]),
             "requirements_usd": sum(r["requirements_usd"] for r in out),
             "funding_usd": sum(r["funding_usd"] for r in out), "left_out": held,
             "funding_rows_read": len(funding), "needs_rows_read": len(needs)}
    return out, extra
