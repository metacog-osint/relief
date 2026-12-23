"""Record small test fixtures from the raw copies of the last collect (data/raw/, git-ignored).

    python tests/make_fixtures.py                       # every lane
    python tests/make_fixtures.py --only hapi reliefweb # some lanes; the others' fixtures stay as they are

The fixtures are cut down on purpose, because the repository may be public and neither publisher allows bulk
reposting: 60 active and 120 baseline IFRC appeals (real records, `next` removed), plus the three regional appeals
the tests name (REGIONAL_CODES) and, for each, its GO emergency cut to id, name and countries; and 60 WHO notices with every
body field replaced by a marker paragraph (titles, ids and dates are real). The marker keeps WHO's `paraeid`
attribute so the terms scan has something to catch.

HDX HAPI (CC BY-IGO): the funding and needs rows of ten countries, the resources they cite, and each dataset's
licence id from HDX's catalogue (nothing else of the catalogue reply). ReliefWeb (no redistribution): 20 current
disasters with ReliefWeb's name replaced by a marker the terms scan catches, and the two report-count replies,
which are counts only. WFP food prices (CC BY-IGO): the Retail rows of six countries, at most six series and four
markets each, the resource they cite and the dataset's licence id. INFORM Severity (CC BY 4.0): the thirteen
monthly workbooks cut to the country sheet's rows for 32 countries (the three that meet RL-IND-6 in December 2026,
then the first others), written again as small workbooks
(tests/xlsx_fixture.py), and the catalogue reply cut to the licence id and each workbook's name, id, link and time.
ECDC public health events (CC BY 4.0, third-party content excluded): one listing page rebuilt from the cards of the
last read dated up to ECDC_UNTIL (so none is after the tests' clock), at most ECDC_COUNT, with each card's summary
replaced by a marker; badges, titles, dates and links are real.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import urllib.parse
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
OUT = ROOT / "tests" / "fixtures"
BODY = ("Response", "FurtherInformation", "Summary", "Epidemiology", "Advice", "Assessment", "Overview")


def latest(source_id: str, needle: str) -> bytes:
    rows = [json.loads(line) for line in (RAW / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    rows = [r for r in rows if r["source_id"] == source_id and needle in r["url"]]
    if not rows:
        raise SystemExit(f"no raw copy for {source_id} {needle}: run tools/relief.py collect first")
    sha = rows[-1]["sha256"][:12]
    return gzip.decompress((RAW / source_id / f"{sha}.json.gz").read_bytes())


REGIONAL_CODES = ("MGR65002", "MDRS1001", "MDRS1007")   # Ukraine and impacted countries, Sudan, Ebola (BVD)


def cut_event(doc: dict) -> dict:
    """A GO emergency record cut to what Relief reads: its id, name and countries (code and name)."""
    return {"id": doc["id"], "name": doc.get("name"),
            "countries": [{"iso": c.get("iso"), "name": c.get("name")} for c in doc.get("countries") or []]}


def ifrc_fixtures(active: dict, hist: dict, event) -> tuple[list, list, dict]:
    """(active, baseline, emergencies) fixture contents. `event(id)` returns a GO emergency reply as a dict."""
    a = active["results"][:60]
    a += [x for x in active["results"][60:] if x.get("code") in REGIONAL_CODES]
    h = hist["results"][:120]
    evs = {str(x["event"]): cut_event(event(x["event"])) for x in a if x.get("code") in REGIONAL_CODES and x.get("event")}
    return a, h, evs


HAPI_COUNTRIES = {"MOZ", "MMR", "SDN", "PSE", "CHL", "AFG", "SSD", "YEM", "UKR", "COD"}
RW_NAME = "[fixture: ReliefWeb name removed]"


def dump(name: str, obj) -> None:
    txt = json.dumps(obj, ensure_ascii=False)
    # ReliefWeb echoes the request URL, appname included, in each reply's href and links; those are dropped below,
    # and no fixture is written while any key value is still in it.
    for env in ("RELIEFWEB_APPNAME", "HDX_HAPI_APP_IDENTIFIER"):
        v = os.environ.get(env)
        if v and (v in txt or urllib.parse.quote(v, safe="") in txt):
            raise SystemExit(f"{name}: {env}'s value is in the fixture; not written")
    if "appname=" in txt:
        raise SystemExit(f"{name}: an appname parameter is in the fixture; not written")
    (OUT / name).write_text(txt, encoding="utf-8")


def strip_echo(doc: dict) -> dict:
    """Drop ReliefWeb's echo of the request URL (it carries the appname)."""
    doc.pop("href", None)
    doc.pop("links", None)
    return doc


def hapi_fixtures() -> None:
    fund = json.loads(latest("hdx-hapi", "coordination-context/funding"))["data"]
    needs = json.loads(latest("hdx-hapi", "humanitarian-needs"))["data"]
    res = json.loads(latest("hdx-hapi", "metadata/resource"))["data"]
    fund = [r for r in fund if r["location_code"] in HAPI_COUNTRIES]
    needs = [r for r in needs if r["location_code"] in HAPI_COUNTRIES and r.get("category") in ("", "total")]
    rids = {r["resource_hdx_id"] for r in fund + needs}
    res = [r for r in res if r["resource_hdx_id"] in rids]
    dump("hapi_funding.json", {"data": fund})
    dump("hapi_needs.json", {"data": needs})
    dump("hapi_resources.json", {"data": res})
    for stub in sorted({r["dataset_hdx_stub"] for r in res}):
        lic = json.loads(latest("hdx-catalogue", f"id={stub}"))["result"]["license_id"]
        dump(f"hdx_package_{stub}.json", {"result": {"name": stub, "license_id": lic}})
    print(f"fixtures: HAPI {len(fund)} funding, {len(needs)} needs rows, {len(res)} resources")


FP_COUNTRIES = ("SDN", "LBY", "TUR", "GTM", "ETH", "UKR")
FP_FIELDS = ("location_code", "admin_level", "resource_hdx_id", "market_code", "commodity_code", "commodity_name",
             "unit", "currency_code", "price_flag", "price_type", "price", "reference_period_start",
             "reference_period_end")


def foodprices_fixtures() -> None:
    rows = [json.loads(line) for line in (RAW / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    pages = {}
    for r in rows:   # the last copy of each page (offset) of the last food-price read
        if r["source_id"] == "hdx-hapi" and "food-prices-market-monitor" in r["url"]:
            pages[urllib.parse.parse_qs(urllib.parse.urlparse(r["url"]).query)["offset"][0]] = r["sha256"][:12]
    if not pages:
        raise SystemExit("no raw copy of the food-price lane: run tools/relief.py collect --only foodprices first")
    data = []
    for sha in pages.values():
        data += json.loads(gzip.decompress((RAW / "hdx-hapi" / f"{sha}.json.gz").read_bytes()))["data"]
    keep, series, markets = [], {}, {}
    for d in data:
        cc = d["location_code"]
        if cc not in FP_COUNTRIES or d.get("admin_level") == 0:
            continue
        k = (d["commodity_code"], d["unit"], d["currency_code"])
        ser = series.setdefault(cc, [])
        if k not in ser and len(ser) < 6:
            ser.append(k)
        mk = markets.setdefault(cc, [])
        if d["market_code"] not in mk and len(mk) < 4:
            mk.append(d["market_code"])
        if k in ser and d["market_code"] in mk:
            keep.append({f: d.get(f) for f in FP_FIELDS})
    dump("hapi_foodprices.json", {"data": keep})
    rids = sorted({d["resource_hdx_id"] for d in keep})
    res = [json.loads(latest("hdx-hapi", f"resource_hdx_id={rid}"))["data"][0] for rid in rids]
    dump("hapi_foodprices_resources.json", {"data": res})
    for stub in sorted({r["dataset_hdx_stub"] for r in res}):
        lic = json.loads(latest("hdx-catalogue", f"id={stub}"))["result"]["license_id"]
        dump(f"hdx_package_{stub}.json", {"result": {"name": stub, "license_id": lic}})
    print(f"fixtures: food prices {len(keep)} rows, {len(res)} resources")


SEV_REQUIRED = ("BGD", "CMR", "ECU", "AFG", "SDN", "UKR", "HTI")
SEV_COUNT = 32   # above severity.MIN_COUNTRIES, so the lane's own floor holds in the tests


def severity_fixtures() -> None:
    import sys
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "tests"))
    from relief import severity
    from xlsx_fixture import workbook
    pkg = json.loads(latest("hdx-catalogue", f"id={severity.DATASET}"))["result"]
    res = severity.monthly_resources(pkg)[:severity.MONTHS]
    rows = [json.loads(line) for line in (RAW / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    sha = {r["url"]: r["sha256"][:12] for r in rows if r["source_id"] == "inform-severity"}
    _, latest_rows = severity.parse((RAW / "inform-severity" / f"{sha[res[0]['url']]}.xlsx").read_bytes())
    pick = list(SEV_REQUIRED) + [c["iso3"] for c in latest_rows if c["iso3"] not in SEV_REQUIRED]
    pick = set(pick[:SEV_COUNT])
    for r in res:
        if r["url"] not in sha:
            raise SystemExit(f"no raw copy of {r['name']}: run tools/relief.py collect --only severity first")
        scale, recs = severity.parse((RAW / "inform-severity" / f"{sha[r['url']]}.xlsx").read_bytes())
        keep = []
        for c in recs:
            if c["iso3"] in pick:
                lu = c["last_updated"]
                day = (date.fromisoformat(lu) - date(1899, 12, 30)).days if lu else None
                keep.append({**c, "drivers": ",".join(c["drivers"]), "country_name": c["iso3"], "last_updated": day})
        y, m = r["month"].split("-")
        (OUT / f"inform_severity_{y}{m}.xlsx").write_bytes(workbook(f"{y}-{m}", keep, scale=scale or "1-10"))
    dump(f"hdx_package_{severity.DATASET}.json",
         {"result": {"name": severity.DATASET, "license_id": pkg["license_id"],
                     "resources": [{"id": r["id"], "name": r["name"], "url": r["url"], "last_modified": r["modified"]}
                                   for r in res]}})
    print(f"fixtures: INFORM Severity {len(res)} workbooks, {len(pick)} countries")


def reliefweb_fixtures() -> None:
    dis = strip_echo(json.loads(latest("reliefweb-api", "/disasters?")))
    dis["data"] = dis["data"][:20]
    for d in dis["data"]:
        for key in ("name", "description", "description-html", "profile"):
            if key in d.get("fields", {}):
                d["fields"][key] = RW_NAME
    dis["count"] = dis["totalCount"] = len(dis["data"])
    dump("rw_disasters.json", dis)
    rows = [json.loads(line) for line in (RAW / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    reps = [r for r in rows if r["source_id"] == "reliefweb-api" and "/reports?" in r["url"]][-2:]
    for name, r in zip(("rw_week.json", "rw_baseline.json"), reps):
        doc = strip_echo(json.loads(gzip.decompress((RAW / "reliefweb-api" / f"{r['sha256'][:12]}.json.gz").read_bytes())))
        doc["data"] = []
        dump(name, doc)
    print(f"fixtures: ReliefWeb {len(dis['data'])} disasters, 2 report-count replies")


ECDC_UNTIL = "2026-11-15"
ECDC_COUNT = 40


def ecdc_fixtures() -> None:
    import re
    rows = [json.loads(line) for line in (RAW / "index.jsonl").read_text(encoding="utf-8").splitlines()]
    seen, cards, paths = set(), [], set()
    for r in rows:
        if r["source_id"] != "ecdc-events" or r["sha256"] in seen:
            continue
        seen.add(r["sha256"])
        f = RAW / "ecdc-events" / f"{r['sha256'][:12]}.html.gz"
        if not f.exists():
            continue
        t = gzip.decompress(f.read_bytes()).decode("utf-8")
        for m in re.finditer(r'<div[^>]*class="ecdc-card[ "][^>]*>.*?(?=<div[^>]*class="ecdc-card[ "]|<nav|</main>)', t, re.S):
            c = m.group(0)
            day = re.search(r"/en/public-health-events/[^/\"]+/(\d{4}-\d{2}-\d{2})", c)
            if not day or day.group(1) > ECDC_UNTIL:
                continue
            c = re.sub(r'(<div class="wysiwyg-content clearfix">).*?(</div>)', r"\1[fixture: ECDC summary removed]\2", c,
                       flags=re.S)
            c = re.sub(r"\s*\n\s*", "\n", c)   # the listing's indentation and blank lines, not its content
            path = re.search(r'href="(/en/public-health-events/[^"]+)"', c).group(1)
            if path not in paths:
                paths.add(path)
                cards.append(c)
    cards.sort(key=lambda c: re.search(r"/(\d{4}-\d{2}-\d{2})\"", c).group(1), reverse=True)
    cards = cards[:ECDC_COUNT]
    page = ('<!DOCTYPE html><html><body><main><p>' + f"{len(cards)} results</p>\n" + "\n".join(cards)
            + "</main></body></html>\n")
    (OUT / "ecdc_p0.html").write_text(page, encoding="utf-8", newline="\n")
    print(f"fixtures: ECDC {len(cards)} listing entries")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", nargs="*", choices=["ifrc", "who", "hapi", "reliefweb", "foodprices", "severity", "ecdc"])
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    only = set(args.only or ["ifrc", "who", "hapi", "reliefweb", "foodprices", "severity", "ecdc"])
    if "hapi" in only:
        hapi_fixtures()
    if "reliefweb" in only:
        reliefweb_fixtures()
    if "foodprices" in only:
        foodprices_fixtures()
    if "severity" in only:
        severity_fixtures()
    if "ecdc" in only:
        ecdc_fixtures()
    if not only & {"ifrc", "who"}:
        return
    active = json.loads(latest("ifrc-go-appeals", "status=0"))
    hist = json.loads(latest("ifrc-go-appeals", "start_date__gte"))
    a, h, evs = ifrc_fixtures(active, hist, lambda ev: json.loads(latest("ifrc-go-appeals", f"/event/{ev}/")))
    (OUT / "ifrc_events.json").write_text(json.dumps(evs, ensure_ascii=False), encoding="utf-8")
    (OUT / "ifrc_active.json").write_text(json.dumps({"count": len(a), "next": None, "results": a}), encoding="utf-8")
    (OUT / "ifrc_history.json").write_text(json.dumps({"count": len(h), "next": None, "results": h}), encoding="utf-8")
    who = json.loads(latest("who-don", "skip=0").decode("utf-8"))
    vals = who["value"][:60]
    for v in vals:
        for f in BODY:
            if f in v:
                v[f] = '<p paraeid="{fixture}">[fixture: WHO notice text removed]</p>'
    (OUT / "who_p0.json").write_text(json.dumps({"value": vals}, ensure_ascii=False), encoding="utf-8")
    print(f"fixtures: {len(a)} active, {len(h)} baseline appeals, {len(vals)} WHO notices")


if __name__ == "__main__":
    main()
