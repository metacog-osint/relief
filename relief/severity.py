"""INFORM Severity Index: how severe each country's humanitarian crisis is this month, against its past year.

Read from HDX dataset inform-global-crisis-severity-index (ACAPS for INFORM; CC BY 4.0): one Excel workbook a
month, listed by HDX's catalogue (`package_show`). Each workbook's sheet "INFORM Severity - country" has one row per
country: the crisis that stands for the country (its id, e.g. AFG001, and name), its drivers, the index, its
category (1 to 5, Very Low to Very High), the trend over the last three months, its reliability and the date ACAPS
last updated it. The row under the headers gives each column's scale: the index ran from 1 to 5 until December 2025
and from 1 to 10 from January 2026, so a month is compared only with months on the same scale.

The latest workbook gives each country's score this month; the twelve before it give its past. RL-IND-6 (feed.py)
is HDX Signals' rule for INFORM Severity as its code has it since August 2026: a score of at least 6 that is higher
than the highest score the country had in the twelve months before. Relief needs at least MIN_PAST of those months
on the same scale (HDX Signals needs all twelve; the scale changed in January 2026, so December 2026 has eleven).

The workbooks are about 2 MB each, so a run reads all thirteen only when HDX's list of them has changed since the
last run (the fingerprint of their resource ids and update times); otherwise it keeps the last run's records.
Standard library only: the workbook is read with zipfile and ElementTree.
"""
from __future__ import annotations

import hashlib
import io
import re
import zipfile
import xml.etree.ElementTree as ET
from datetime import date, timedelta

from . import iso

DATASET = "inform-global-crisis-severity-index"
PACKAGE_URL = "https://data.humdata.org/api/3/action/package_show?id=" + DATASET
DATASET_URL = "https://data.humdata.org/dataset/" + DATASET
# As read from HDX's package_show on 23 Dec 2026, used only when HDX's catalogue cannot be read.
RECORDED_LICENCE = "cc-by"
OPEN_LICENCES = {"cc-by": "CC BY 4.0"}
LICENCE_URL = "https://creativecommons.org/licenses/by/4.0/"
SHEET = "INFORM Severity - country"
MONTHS = 13          # the latest month and the twelve before it
MIN_COUNTRIES = 30   # fewer countries than this in the latest workbook means it was not read right (about 80 in 2026)
MIN_PAST = 6         # RL-IND-6 needs at least this many of the twelve months before on the same scale

_M = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_NAME = re.compile(r"^(\d{4})(\d{2})\b")
# Header text in row 2 -> record field. Matched on the start of the header, case and spacing ignored.
COLUMNS = {"crisis": "name", "crisis id": "crisis_id", "country": "country_name", "iso3": "iso3",
           "drivers": "drivers", "inform severity index": "score", "trend": "trend", "reliability": "reliability",
           "last updated": "last_updated"}


def monthly_resources(package: dict) -> list[dict]:
    """The newest workbook for each month, newest month first: [{month, id, url, modified, name}]."""
    by_month: dict[str, dict] = {}
    for r in package.get("resources") or []:
        m = _NAME.match(r.get("name") or "")
        if not m or not (r.get("url") or "").lower().endswith(".xlsx"):
            continue
        month = f"{m.group(1)}-{m.group(2)}"
        row = {"month": month, "id": r.get("id"), "url": r["url"], "modified": r.get("last_modified") or "",
               "name": r.get("name")}
        if month not in by_month or row["modified"] > by_month[month]["modified"]:
            by_month[month] = row
    return [by_month[m] for m in sorted(by_month, reverse=True)]


def fingerprint(resources: list[dict]) -> str:
    text = "\n".join(f"{r['month']} {r['id']} {r['modified']}" for r in resources)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _col(ref: str) -> str:
    return "".join(ch for ch in ref if ch.isalpha())


def _excel_day(v: str | None) -> str | None:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return None
    if not 30000 < n < 80000:
        return None
    return (date(1899, 12, 30) + timedelta(days=int(n))).isoformat()


def read_sheet(blob: bytes, sheet: str = SHEET) -> list[dict[str, str]]:
    """The named sheet's rows as {column letter: text}, in order (row number kept as '_row')."""
    z = zipfile.ZipFile(io.BytesIO(blob))
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = {x.get("Id"): x.get("Target") for x in ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))}
    target = None
    for s in wb.iter(_M + "sheet"):
        if s.get("name") == sheet:
            t = rels[s.get(_R + "id")]
            target = t.lstrip("/") if t.startswith("/") else "xl/" + t
    if target is None:
        raise ValueError(f"no sheet {sheet!r} in the workbook")
    strings = []
    if "xl/sharedStrings.xml" in z.namelist():
        strings = ["".join(t.text or "" for t in si.iter(_M + "t"))
                   for si in ET.fromstring(z.read("xl/sharedStrings.xml"))]
    out = []
    for row in ET.fromstring(z.read(target)).iter(_M + "row"):
        d = {"_row": row.get("r")}
        for c in row.iter(_M + "c"):
            t, v = c.get("t"), c.find(_M + "v")
            x = v.text if v is not None else None
            if t == "s" and x is not None:
                x = strings[int(x)]
            elif t == "inlineStr":
                x = "".join(q.text or "" for q in c.iter(_M + "t"))
            if x not in (None, ""):
                d[_col(c.get("r"))] = x.strip()
        out.append(d)
    return out


def parse(blob: bytes) -> tuple[str | None, list[dict]]:
    """One workbook: (the index's scale, e.g. '1-10', and its countries: [{crisis_id, name, country (alpha-2),
    iso3, drivers, score, category, ...}])."""
    rows = read_sheet(blob)
    head = next((r for r in rows if any((v or "").strip().lower() == "crisis id" for v in r.values())), None)
    if head is None:
        raise ValueError("no header row with CRISIS ID")
    cols: dict[str, str] = {}
    cat_cols = []
    for letter, text in head.items():
        if letter == "_row":
            continue
        t = " ".join(text.lower().split())
        if t == "inform severity category":
            cat_cols.append(letter)
            continue
        for k, field in COLUMNS.items():
            if field not in cols.values() and (t == k or (k in ("trend", "last updated") and t.startswith(k))):
                cols[letter] = field
    missing = {"crisis_id", "name", "iso3", "score"} - set(cols.values())
    if missing:
        raise ValueError(f"columns not found: {sorted(missing)}")
    cat_cols.sort(key=lambda c: (len(c), c))
    score_col = next(c for c, f in cols.items() if f == "score")
    scale = None
    for r in rows:
        m = re.fullmatch(r"\((\d+)\s*-\s*(\d+)\)", r.get(score_col) or "")
        if m:
            scale = f"{m.group(1)}-{m.group(2)}"
            break
    out = []
    for r in rows:
        rec = {f: r.get(c) for c, f in cols.items()}
        cid = rec.get("crisis_id") or ""
        if not re.fullmatch(r"[A-Z]{3}\d{3}", cid):
            continue
        try:
            score = round(float(rec["score"]), 1)
        except (TypeError, ValueError):
            score = None
        cat_n = r.get(cat_cols[0]) if cat_cols else None
        out.append({
            "crisis_id": cid,
            "name": rec.get("name"),
            "iso3": rec.get("iso3"),
            "country": iso.a2(rec.get("iso3")),
            "drivers": [d.strip() for d in (rec.get("drivers") or "").split(",") if d.strip()],
            "score": score,
            "category": int(float(cat_n)) if cat_n and re.fullmatch(r"\d(\.0+)?", cat_n) else None,
            "category_name": r.get(cat_cols[1]) if len(cat_cols) > 1 else None,
            "trend": rec.get("trend"),
            "reliability": rec.get("reliability"),
            "last_updated": _excel_day(rec.get("last_updated")),
        })
    return scale, out


def _mi(month: str) -> int:
    return int(month[:4]) * 12 + int(month[5:7])


def build(months: list[tuple[dict, str | None, list[dict]]], licence_id: str,
          updated: str | None) -> tuple[list[dict], dict]:
    """(records, extra) from [(resource, scale, its countries)], newest month first. Only the latest month's
    countries are published, each with its scores in the twelve months before on the same scale."""
    if licence_id not in OPEN_LICENCES:
        raise ValueError(f"INFORM Severity's HDX licence is {licence_id!r}, not an open licence Relief publishes")
    (latest_res, scale, latest), past = months[0], months[1:]
    if not scale:
        raise ValueError("the latest workbook gives no scale for the index")
    m0 = _mi(latest_res["month"])
    scores, other_scale = {}, []
    for res, sc, rows in past:
        if not 1 <= m0 - _mi(res["month"]) <= 12:
            continue
        if sc != scale:
            other_scale.append(res["month"])
            continue
        scores[res["month"]] = {c["iso3"]: c["score"] for c in rows if c["score"] is not None}
    out, held = [], {"no_country": 0, "no_score": 0}
    for c in latest:
        if c["score"] is None:
            held["no_score"] += 1
            continue
        if not c["country"]:
            held["no_country"] += 1
            continue
        hist = {m: s[c["iso3"]] for m, s in sorted(scores.items()) if c["iso3"] in s}
        out.append({
            "key": f"sev:{c['country']}",
            "lane": "severity",
            "country": c["country"],
            "crisis": {"id": c["crisis_id"], "name": c["name"], "drivers": c["drivers"]},
            "severity": {"month": latest_res["month"], "score": c["score"], "scale": scale,
                         "category": c["category"],
                         "category_name": c["category_name"], "trend": c["trend"], "reliability": c["reliability"],
                         "past": hist, "past_max": max(hist.values()) if hist else None,
                         "past_months": len(hist), "last_updated": c["last_updated"]},
            "period_start": latest_res["month"] + "-01",
            "source": {"dataset": DATASET, "url": DATASET_URL, "file": latest_res["name"],
                       "file_url": latest_res["url"], "updated": updated or latest_res["modified"] or None,
                       "licence_id": licence_id, "licence": OPEN_LICENCES[licence_id]},
            "url": DATASET_URL,
        })
    extra = {"published": len(out), "left_out": held, "latest_month": latest_res["month"], "scale": scale,
             "months_read": [res["month"] for res, _, _ in months], "months_other_scale": sorted(other_scale)}
    return out, extra
