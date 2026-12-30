"""Relief CLI: collect, build and check.

    python tools/relief.py collect               # fetch every lane, write data/snapshot.json
    python tools/relief.py collect --only who    # one or more lanes; the rest keep their last copy
    python tools/relief.py build                 # build site/ from data/snapshot.json
    python tools/relief.py check                 # registers, feed linter, terms scan
    python tools/relief.py archive               # append what the live view drops to history/ (public: for IFRC
                                                 # appeals an index and counts only)
    python tools/relief.py archive-full --dir D  # full appeal records into D/appeals.jsonl (restored from the private
                                                 # archive, uploaded again by the workflow); never under history/
    python tools/relief.py retire-legacy --dir D # remove the old public history/appeals.jsonl once D holds all of it

collect never falls back to made-up data. A lane that fails keeps its last good copy (from_previous) or stays
empty, and the snapshot's "lanes" block says which. The hapi and reliefweb lanes need their keys in the environment
(HDX_HAPI_APP_IDENTIFIER for hapi and foodprices, RELIEFWEB_APPNAME); without one, that lane fails and the others run. Key values never
reach a recorded URL, an error message, the snapshot or the site.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.parse
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "doctrine" / "kit" / "python"))

from relief import (archive, ecdc, feed, fetch, foodprices, hapi, ifrc, marks, methodpage, reliefweb,  # noqa: E402
                    severity, who_don, worldmap)
from tic_doctrine import contract, registers  # noqa: E402
from tic_doctrine.lint import check_header  # noqa: E402

LANES = ["ifrc", "who", "hapi", "reliefweb", "foodprices", "severity", "ecdc"]
KEY_NAMES = (hapi.KEY_ENV, reliefweb.KEY_ENV)


def _scrub(text: str, keys: dict) -> str:
    """Remove key values (plain and URL-encoded) from text bound for the snapshot or a log."""
    for name in KEY_NAMES:
        v = keys.get(name)
        if v:
            text = text.replace(v, "<key>").replace(urllib.parse.quote(v, safe=""), "<key>")
    return text


def _today(now: str):
    return datetime.fromisoformat(now.replace("Z", "+00:00")).date()


def _pages(source_id, first_url, raw_dir, getter, limit=20):
    """Follow GO's `next` links. Returns (results, fetch records, count GO states)."""
    url, results, recs, count = first_url, [], [], 0
    for _ in range(limit):
        body, rec = fetch.fetch(source_id, url, raw_dir, "json", timeout=90, getter=getter, gz=True)
        recs.append(rec)
        page, nxt, count = ifrc.parse_page(body)
        results += page
        if not nxt:
            break
        url = nxt
    else:
        raise ValueError(f"more than {limit} pages at {first_url}")
    if count and len(results) < count:
        raise ValueError(f"read {len(results)} of {count} appeals")
    return results, recs, count


def _lane_ifrc(raw_dir, now, getter, keys, previous=None):
    today = _today(now)
    active, r1, n_active = _pages("ifrc-go-appeals", ifrc.ACTIVE_URL, raw_dir, getter)
    start = ifrc.baseline_start(today).isoformat()
    history, r2, _ = _pages("ifrc-go-appeals", ifrc.HISTORY_URL.format(start=start), raw_dir, getter)
    earlier, r3, _ = _pages("ifrc-go-appeals", ifrc.EARLIER_URL.format(start=start), raw_dir, getter)
    if n_active < 50:
        raise ValueError(f"only {n_active} active appeals: GO's reply looks wrong")
    records, extra = ifrc.build(active, history, today, earlier)

    def read_event(ev_id):
        body, rec = fetch.fetch("ifrc-go-appeals", ifrc.EVENT_URL.format(id=ev_id), raw_dir, "json", timeout=90,
                                getter=getter, gz=True)
        r3.append(rec)
        return body

    # one emergency read failing fails only that emergency (ifrc.add_countries), never the lane
    extra["emergencies_read"], extra["emergencies_unread"] = ifrc.add_countries(records, read_event, previous)
    return {"records": records, "extra": extra, "archive": ifrc.all_records(active, history)}, r1 + r2 + r3


def _lane_who(raw_dir, now, getter, keys, previous=None):
    values, recs = [], []
    for i in range(who_don.PAGES):
        body, rec = fetch.fetch("who-don", who_don.PAGE_URL.format(skip=100 * i), raw_dir, "json", timeout=90,
                                getter=getter, gz=True)
        recs.append(rec)
        page = who_don.parse_page(body)
        values += page
        if len(page) < 100:
            break
    if len(values) < 50:
        raise ValueError(f"WHO DON read only {len(values)} notices")
    records, extra = who_don.build(values, _today(now))
    return {"records": records, "extra": extra, "archive": who_don.all_records(values)}, recs


def _lane_ecdc(raw_dir, now, getter, keys, previous=None, full_read_at=None):
    """ECDC's public health events listing, type Outbreaks, newest first, page by page until a page reaches past the
    publishing window, a page adds nothing new, ECDC's stated total is read, or MAX_PAGES (about 1 call a second).

    ECDC has served some clients its default view for the same address (active events of every type, 25 a page, the
    filter and sort not applied), so the lane keeps only the Outbreaks entries itself and records whether the filter
    held; when it did not, the read covers active events only and is never complete.

    A read is full when the filter held and it reached ECDC's oldest entry or the publishing window's edge. After a
    short read the lane keeps the events of the last full one (`previous`, read at `full_read_at`) and lays the newer
    updates over them; with no full read to keep, it publishes the short one. `extra.list` says which."""
    cutoff = (_today(now) - timedelta(days=ecdc.PUBLISH_DAYS)).isoformat()
    entries, recs, total, seen, reached = [], [], None, set(), False
    for page in range(ecdc.MAX_PAGES):
        if page and getter is None:
            time.sleep(1.1)
        body, rec = fetch.fetch("ecdc-events", ecdc.LIST_URL.format(page=page), raw_dir, "html", timeout=90,
                                getter=getter, gz=True)
        recs.append(rec)
        got, stated = ecdc.parse_page(body)
        total = stated if stated is not None else total
        new = [e for e in got if e["url"] not in seen]
        seen.update(e["url"] for e in new)
        entries += new
        reached = bool(got) and min(e["update_day"] for e in got) < cutoff
        if not new or (total is not None and len(entries) >= total) or reached:
            break
    if len(entries) < ecdc.MIN_ENTRIES:
        raise ValueError(f"ECDC's listing gave only {len(entries)} entries")
    outbreaks = [e for e in entries if e["event_type"] == ecdc.OUTBREAKS]
    filtered = len(outbreaks) == len(entries)
    if not outbreaks:
        raise ValueError("ECDC's listing gave no Outbreaks entries")
    complete = filtered and total is not None and len(entries) >= total
    records, extra = ecdc.build(outbreaks, _today(now), complete)
    if filtered and (complete or reached):
        extra.update({"list": "full", "full_read_at": now})
    elif full_read_at and previous:
        records, counts = ecdc.overlay(previous, outbreaks, _today(now))
        extra.update({**counts, "list": "kept", "full_read_at": full_read_at})
    else:
        extra.update({"list": "short", "full_read_at": None})
    extra.update({"stated_total": total, "filter_applied": filtered, "pages": len(recs),
                  "other_types_left_out": len(entries) - len(outbreaks)})
    extra["coverage"] = ecdc.coverage(extra)
    return {"records": records, "extra": extra}, recs


def _hapi_pages(url_t, raw_dir, getter, headers, max_pages=10, **fmt):
    """Follow HAPI's offset paging (10,000 rows a call), about one call a second as HAPI asks. A page that meets a
    passing server error is tried again (fetch.RETRY_WAITS), because one failed page would lose the whole read."""
    rows, recs = [], []
    for page in range(max_pages):
        if getter is None:
            time.sleep(1.1)
        body, rec = fetch.fetch("hdx-hapi", url_t.format(offset=10000 * page, **fmt), raw_dir, "json", timeout=120,
                                getter=getter, gz=True, headers=headers, waits=fetch.RETRY_WAITS)
        recs.append(rec)
        got = hapi.parse(body)
        rows += got
        if len(got) < 10000:
            return rows, recs
    raise ValueError(f"more than {max_pages} pages at {url_t.split('?')[0]}")


def _lane_hapi(raw_dir, now, getter, keys, previous=None):
    key = keys.get(hapi.KEY_ENV)
    if not key:
        raise RuntimeError(f"{hapi.KEY_ENV} is not set")
    headers = {hapi.HEADER: key}
    today = _today(now)
    start = hapi.read_from(today)
    funding, r1 = _hapi_pages(hapi.FUNDING_URL, raw_dir, getter, headers, start=start)
    needs, r2 = _hapi_pages(hapi.NEEDS_URL, raw_dir, getter, headers, start=start)
    resources, r3 = _hapi_pages(hapi.RESOURCE_URL, raw_dir, getter, headers)
    if len(funding) < 50:
        raise ValueError(f"HAPI funding read only {len(funding)} rows")
    res = {r["resource_hdx_id"]: r for r in resources if r.get("resource_hdx_id")}
    stubs = sorted({(res.get(x.get("resource_hdx_id")) or {}).get("dataset_hdx_stub") for x in funding + needs} - {None})
    licences, checked, recs = {}, {}, r1 + r2 + r3
    for stub in stubs:
        try:
            body, rec = fetch.fetch("hdx-catalogue", hapi.HDX_PACKAGE.format(id=stub), raw_dir, "json", timeout=60,
                                    getter=getter, gz=True)
            recs.append(rec)
            licences[stub] = json.loads(body)["result"]["license_id"]
            checked[stub] = {"licence_id": licences[stub], "read": "live"}
        except Exception as exc:  # HDX's catalogue sits behind a bot check that may refuse a runner
            if stub in hapi.RECORDED_LICENCES:
                licences[stub] = hapi.RECORDED_LICENCES[stub]
                checked[stub] = {"licence_id": licences[stub], "read": "recorded 18 Nov 2026",
                                 "error": f"{type(exc).__name__}"[:80]}
            else:
                checked[stub] = {"licence_id": None, "read": "unread", "error": f"{type(exc).__name__}"[:80]}
    records, extra = hapi.build(funding, needs, resources, licences, today)
    extra["licences"] = checked
    if not records:
        raise ValueError("HAPI gave no current plan with an open licence")
    return {"records": records, "extra": extra}, recs


def _lane_foodprices(raw_dir, now, getter, keys, previous=None):
    """WFP market prices through HDX HAPI: Retail, actual, from four months back (about 10 pages in Dec 2026)."""
    key = keys.get(hapi.KEY_ENV)
    if not key:
        raise RuntimeError(f"{hapi.KEY_ENV} is not set")
    headers = {hapi.HEADER: key}
    rows, recs = _hapi_pages(foodprices.URL, raw_dir, getter, headers, max_pages=25,
                             start=foodprices.start_day(_today(now)))
    if len(rows) < foodprices.MIN_ROWS:
        raise ValueError(f"HAPI food prices read only {len(rows)} rows")
    resources = []
    for rid in sorted({r.get("resource_hdx_id") for r in rows} - {None}):
        if getter is None:
            time.sleep(1.1)
        body, rec = fetch.fetch("hdx-hapi", foodprices.RESOURCE_URL.format(id=urllib.parse.quote(rid, safe="")),
                                raw_dir, "json", timeout=60, getter=getter, gz=True, headers=headers,
                                waits=fetch.RETRY_WAITS)
        recs.append(rec)
        resources += hapi.parse(body)
    licences, checked = {}, {}
    for stub in sorted({r.get("dataset_hdx_stub") for r in resources} - {None}):
        try:
            body, rec = fetch.fetch("hdx-catalogue", hapi.HDX_PACKAGE.format(id=stub), raw_dir, "json", timeout=60,
                                    getter=getter, gz=True)
            recs.append(rec)
            licences[stub] = json.loads(body)["result"]["license_id"]
            checked[stub] = {"licence_id": licences[stub], "read": "live"}
        except Exception as exc:  # HDX's catalogue sits behind a bot check that may refuse a runner
            if stub == foodprices.DATASET:
                licences[stub] = foodprices.RECORDED_LICENCE
                checked[stub] = {"licence_id": licences[stub], "read": "recorded 23 Dec 2026",
                                 "error": f"{type(exc).__name__}"[:80]}
            else:
                checked[stub] = {"licence_id": None, "read": "unread", "error": f"{type(exc).__name__}"[:80]}
    records, extra = foodprices.build(rows, resources, licences)
    extra["licences"] = checked
    if not records:
        raise ValueError("HAPI food prices gave no country with an open licence and enough series")
    return {"records": records, "extra": extra}, recs


def _lane_severity(raw_dir, now, getter, keys, previous=None):
    """INFORM Severity (ACAPS for INFORM) on HDX: the catalogue's list of monthly workbooks, then the latest 13 of
    them, but only when that list changed since the last read (each is about 2 MB); otherwise the last records."""
    body, rec = fetch.fetch("hdx-catalogue", severity.PACKAGE_URL, raw_dir, "json", timeout=60, getter=getter, gz=True)
    recs = [rec]
    package = json.loads(body)["result"]
    licence_id = package.get("license_id")
    resources = severity.monthly_resources(package)[:severity.MONTHS]
    if not resources:
        raise ValueError("HDX lists no monthly INFORM Severity workbook")
    fp = severity.fingerprint(resources)
    if previous and all((r.get("source") or {}).get("fingerprint") == fp for r in previous) \
            and all((r.get("source") or {}).get("licence_id") == licence_id for r in previous):
        sv = previous[0]["severity"]
        return {"records": previous, "extra": {"published": len(previous), "latest_month": sv["month"],
                                               "scale": sv.get("scale"), "reused_last_read": True}}, recs
    months = []
    for res in resources:
        if getter is None:
            time.sleep(1.1)
        blob, rec = fetch.fetch("inform-severity", res["url"], raw_dir, "xlsx", timeout=180, getter=getter)
        recs.append(rec)
        scale, rows = severity.parse(blob)
        months.append((res, scale, rows))
    if len(months[0][2]) < severity.MIN_COUNTRIES:
        raise ValueError(f"the latest INFORM Severity workbook gave only {len(months[0][2])} countries")
    records, extra = severity.build(months, licence_id, resources[0]["modified"])
    for r in records:
        r["source"]["fingerprint"] = fp
    extra["reused_last_read"] = False
    return {"records": records, "extra": extra}, recs


def _lane_reliefweb(raw_dir, now, getter, keys, previous=None):
    key = keys.get(reliefweb.KEY_ENV)
    if not key:
        raise RuntimeError(f"{reliefweb.KEY_ENV} is not set")
    sq = {"appname": key}
    w = reliefweb.windows(now)
    docs, recs = [], []
    for url in (reliefweb.disasters_url(), reliefweb.reports_url(*w["week"]), reliefweb.reports_url(*w["baseline"])):
        body, rec = fetch.fetch("reliefweb-api", url, raw_dir, "json", timeout=90, getter=getter, gz=True,
                                secret_query=sq)
        recs.append(rec)
        docs.append(reliefweb.parse(body))
    dis = docs[0]
    if int(dis.get("totalCount") or 0) > len(dis.get("data") or []):
        raise ValueError("ReliefWeb listed more current disasters than one call returns")
    if len(dis.get("data") or []) < 10:
        raise ValueError(f"ReliefWeb listed only {len(dis.get('data') or [])} current disasters")
    records, extra = reliefweb.build(dis, docs[1], docs[2], now)
    records += reliefweb.country_records(extra, feed.ind4)
    return {"records": records, "extra": extra}, recs


# Each lane: (raw_dir, now, getter, keys, previous) -> (result, fetch records); previous is the lane's records in
# the last snapshot. The ecdc lane also takes the time those records were last read in full.
LANE_FN = {"ifrc": _lane_ifrc, "who": _lane_who, "hapi": _lane_hapi, "reliefweb": _lane_reliefweb,
           "foodprices": _lane_foodprices, "severity": _lane_severity, "ecdc": _lane_ecdc}


def _ecdc_full_read_at(extra: dict, lane: dict) -> str | None:
    """When the kept ECDC list was last read in full. A snapshot from before relief-0.13 says only that the filter
    held on that read."""
    if "full_read_at" in extra:
        return extra["full_read_at"]
    return lane.get("fetched_at") if extra.get("filter_applied") else None


def collect(root: Path = ROOT, getter=None, only: list[str] | None = None, now: str | None = None,
            keys: dict | None = None) -> dict:
    data_dir = root / "data"
    raw_dir = data_dir / "raw"
    snap_path = data_dir / "snapshot.json"
    prev = json.loads(snap_path.read_text(encoding="utf-8")) if snap_path.exists() else {}
    now = now or fetch.now_utc()
    keys = dict(os.environ) if keys is None else keys
    snap = {"generated_at": now, "method_version": feed.METHOD, "lanes": {}, "records": {}, "extra": {}, "archive": {}}
    for lane in LANES:
        prev_lane = (prev.get("lanes") or {}).get(lane) or {}
        keep = lambda: ((prev.get("records") or {}).get(lane, []), (prev.get("extra") or {}).get(lane, {}))  # noqa: E731
        if only and lane not in only:
            snap["records"][lane], snap["extra"][lane] = keep()
            snap["lanes"][lane] = {**prev_lane, "from_previous": True} if prev_lane else {"status": "not run"}
            continue
        more = {"full_read_at": _ecdc_full_read_at((prev.get("extra") or {}).get(lane) or {}, prev_lane)} \
            if lane == "ecdc" else {}
        try:
            result, recs = LANE_FN[lane](raw_dir, now, getter, keys,
                                         previous=(prev.get("records") or {}).get(lane) or [], **more)
            snap["records"][lane] = result["records"]
            snap["extra"][lane] = result["extra"]
            snap["archive"][lane] = result.get("archive") or []
            snap["lanes"][lane] = {"status": "ok", "fetched_at": now, "from_previous": False,
                                   "items": len(result["records"]), "failures": 0,
                                   "fetches": [{k: r[k] for k in ("url", "sha256", "bytes")} for r in recs]}
        except Exception as exc:
            had = bool(prev_lane.get("fetched_at"))
            snap["records"][lane], snap["extra"][lane] = keep() if had else ([], {})
            snap["lanes"][lane] = {"status": "failed", "error": _scrub(f"{type(exc).__name__}: {exc}", keys)[:300],
                                   "failed_at": now,
                                   "from_previous": had, "fetched_at": prev_lane.get("fetched_at"),
                                   "items": len(snap["records"][lane]),
                                   "failures": int(prev_lane.get("failures") or 0) + 1}
    data_dir.mkdir(parents=True, exist_ok=True)
    snap_path.write_text(json.dumps(snap, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return snap


def all_records(snap: dict) -> list[dict]:
    return [r for lane in LANES for r in (snap.get("records") or {}).get(lane, [])]


def page_data(snap: dict, records: list[dict], feed_doc: dict) -> dict:
    rows = []
    for r in records:
        iid = feed.item_id(r["key"])
        summ = feed.summary(r, snap["generated_at"])
        hit = feed.rule(r["lane"], r, snap["generated_at"])
        rows.append({"id": iid, **{k: v for k, v in r.items() if k != "key"}, "summary": summ,
                     "in_feed": not r.get("past_end_date"), "unusual": hit["indicator"] if hit else None})
    ccs = sorted({c for r in records for c in ([r["country"]] if r.get("country") else []) + (r.get("countries") or [])
                  + ([r["recorded_country"]] if r.get("recorded_country") else [])}
                 | {c["country"] for c in ((snap.get("extra") or {}).get("reliefweb") or {}).get("countries") or []}
                 | {p["country"] for p in ((snap.get("extra") or {}).get("hapi") or {}).get("without_amount") or []}
                 | set(((snap.get("extra") or {}).get("foodprices") or {}).get("national_average_only") or []))
    marked = marks.build([r for r in records if not r.get("past_end_date")], snap["generated_at"])
    return {"generated_at": snap["generated_at"], "method_version": snap["method_version"], "name": feed.NAME,
            "marked": marked, "reading": marks.reading(marked, snap["generated_at"]),
            "lanes": {k: {**{kk: vv for kk, vv in v.items() if kk != "fetches"},
                          **({"error_text": feed.error_text(v["error"])} if v.get("error") else {})}
                      for k, v in snap["lanes"].items()},
            "extra": snap.get("extra") or {}, "items": rows,
            "country_names": {c: feed._name(c) for c in ccs}}  # noqa: SLF001


def build_site(root: Path = ROOT, snapshot: dict | None = None) -> dict[str, str]:
    snap_path = root / "data" / "snapshot.json"
    if snapshot is None:
        if not snap_path.exists():
            raise SystemExit("No data/snapshot.json. Run `python tools/relief.py collect` first; "
                             "Relief does not build from made-up data.")
        snapshot = json.loads(snap_path.read_text(encoding="utf-8"))
    snap = snapshot
    records = all_records(snap)
    for r in records:   # a last good copy can be from before the rule that holds a price jump back
        if r["lane"] == "foodprices":
            r["food_prices"] = foodprices.hold(r["food_prices"])
    # The feed (and so COP) carries current appeals only: IFRC keeps many appeals Active long after their end
    # date (205 of 366 on 16 Nov 2026), which is IFRC's housekeeping, not a current need. The page lists them all,
    # marked, so nothing is hidden.
    current = [r for r in records if not r.get("past_end_date")]
    feed_doc = feed.build_feed(current, snap["generated_at"],
                               feed.health(snap.get("lanes") or {}, current, snap.get("extra") or {}))

    def dump(obj) -> str:
        return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"

    files = {"data/feed.geojson": dump(feed_doc), "data/snapshot.json": dump(page_data(snap, records, feed_doc))}
    src_dir = root / "site_src"
    if src_dir.exists():
        for p in sorted(src_dir.rglob("*")):
            if p.is_file():
                files[p.relative_to(src_dir).as_posix()] = (p.read_bytes() if p.suffix == ".png"
                                                            else p.read_text(encoding="utf-8"))
    for p in sorted((root / "doctrine").glob("*.md")):
        files[f"doctrine/{p.name}"] = p.read_text(encoding="utf-8")
    # The method and the validation page as pages of the site, beside their Markdown: a browser shows a .md file as
    # raw text.
    for name in methodpage.DESCRIPTIONS:
        doc = root / "doctrine" / name
        if doc.exists():
            files[f"doctrine/{doc.stem}.html"] = methodpage.render(doc.read_text(encoding="utf-8"), name)
    figures = root / "doctrine" / "validation.json"
    if figures.exists():
        files["doctrine/validation.json"] = figures.read_text(encoding="utf-8")
    # The map's country outlines, projected and thinned from the kit's copy of Natural Earth.
    kit_countries = root / "doctrine" / "kit" / "geo" / "countries.json"
    if kit_countries.exists():
        files["data/world.json"] = worldmap.world_json(kit_countries)
    out_dir = root / "site"
    out_dir.mkdir(parents=True, exist_ok=True)
    for rel, txt in files.items():
        dest = out_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(txt, bytes):
            dest.write_bytes(txt)
        else:
            dest.write_text(txt, encoding="utf-8", newline="\n")
    files.update(build_feeds(feed_doc, out_dir))
    return files


FEED_LANES = ("ifrc", "who", "hapi", "rw", "rwc", "fp", "sev", "ecdc")


def build_feeds(feed_doc: dict, out_dir: Path) -> dict[str, str]:
    """Subscribable feeds (kit 0.6.36): Atom and JSON Feed of every item, one pair for the unusual ones, and one per
    lane (the second part of the item id: ifrc, who, hapi, rw for ReliefWeb disasters, rwc for its country report counts, fp for food prices, sev for INFORM Severity, ecdc for ECDC), under site/feeds/. The lane is set on a copy,
    so data/feed.geojson is unchanged."""
    from tic_doctrine import feeds as tic_feeds
    copy = json.loads(json.dumps(feed_doc))
    for f in copy.get("features", []):
        p = f["properties"]
        p["feed_lane"] = p["id"].split("-")[1].lower()
    dest = out_dir / "feeds"
    tic_feeds.build(copy, dest, site=feed.SITE, title="Relief", by=[("lane", "feed_lane")],
                    views=[("unusual", "tier", ["anomaly"])], known={"lane": list(FEED_LANES)})
    return {p.relative_to(out_dir).as_posix(): p.read_text(encoding="utf-8") for p in sorted(dest.rglob("*")) if p.is_file()}


# Links the published output may carry: the publishers' own pages and the references we cite.
ALLOWED_URL_PREFIXES = (
    "https://go.ifrc.org/", "https://goadmin.ifrc.org/api/v2/appeal/", "https://www.ifrc.org/",
    "https://www.who.int/emergencies/disease-outbreak-news/", "https://www.who.int/api/news/diseaseoutbreaknews",
    "https://www.who.int/about/policies/", "https://raw.githubusercontent.com/IFRCGo/",
    "https://relief.theintelligence.company", "https://theintelligence.company",
    "https://github.com/metacog-osint/tic-doctrine", "https://creativecommons.org/",
    "http://www.w3.org/2005/Atom", "https://jsonfeed.org/version/",
    "https://data.humdata.org/dataset/", "https://reliefweb.int/disaster/", "https://reliefweb.int/country/",
    "https://reliefweb.int/taxonomy/term/",
    "https://www.ecdc.europa.eu/en/public-health-events", "https://www.ecdc.europa.eu/en/ecdc-intellectual-property-notices",
)
URL_IN_TEXT = re.compile(r"https?://[^\s\"'<>)\]]+")
# WHO's notice body fields must never reach the site (WHO's terms: no substantial reproduction).
WHO_BODY_FIELDS = ("Overview", "Epidemiology", "Assessment", "Advice", "Response", "FurtherInformation", "Summary")
# ReliefWeb's text (terms: no redistribution or compilation) and the fields of the lanes Relief does not publish:
# IPC food-security phases (IPC's terms conflict with HDX's listing) and IOM DTM displacement (no redistribution).
RELIEFWEB_TEXT_FIELDS = ("description", "description-html", "body", "body-html", "profile", "headline")
HELD_FIELDS = ("ipc_phase", "ipc_type", "population_in_phase", "population_fraction_in_phase", "reporting_round",
               "assessment_type")
KEY_MARKERS = ("appname=", "app_identifier=", "X-HDX-HAPI-APP-IDENTIFIER")


def terms_scan(paths: list[Path], keys: dict | None = None) -> list[str]:
    keys = dict(os.environ) if keys is None else keys
    secrets = [v for v in (keys.get(n) for n in KEY_NAMES) if v and len(v) >= 6]
    errs = []
    for p in paths:
        txt = p.read_text(encoding="utf-8")
        fields_in = txt
        if p.suffix == ".json" and p.parent.name != "data" and "feeds" in p.parts:
            # A JSON Feed's own top-level "description" is the feed's one-line subtitle, not ReliefWeb's field.
            try:
                doc = json.loads(txt)
                doc.pop("description", None)
                fields_in = json.dumps(doc, ensure_ascii=False)
            except ValueError:
                pass
        for f in RELIEFWEB_TEXT_FIELDS + HELD_FIELDS:
            if f'"{f}"' in fields_in:
                errs.append(f"{p.name}: field {f} is in the published output (ReliefWeb text, IPC or DTM)")
        for m in KEY_MARKERS:
            if m in txt:
                errs.append(f"{p.name}: an API key parameter ({m}) is in the published output")
        if any(s in txt or urllib.parse.quote(s, safe="") in txt for s in secrets):
            errs.append(f"{p.name}: an API key value is in the published output")
        if "[fixture: ReliefWeb" in txt:
            errs.append(f"{p.name}: ReliefWeb text (fixture marker) is in the published output")
        for m in URL_IN_TEXT.finditer(txt):
            if not m.group(0).startswith(ALLOWED_URL_PREFIXES):
                errs.append(f"{p.name}: URL outside the allowed publisher pages: {m.group(0)[:80]}")
        for f in WHO_BODY_FIELDS:
            if f'"{f}"' in txt:
                errs.append(f"{p.name}: WHO body field {f} is in the published output")
        if "ecdc-card" in txt or "wysiwyg-content" in txt:  # ECDC's listing markup, which holds its entry text
            errs.append(f"{p.name}: ECDC listing HTML is in the published output")
        if "paraeid" in txt:  # an attribute in every WHO notice body paragraph
            errs.append(f"{p.name}: WHO notice HTML is in the published output")
    return errs


def _refuse_constant(token: str):
    raise ValueError(f"{token} is not JSON: every number must be finite")


def check_all(root: Path = ROOT) -> list[str]:
    errs = registers.check(root / "doctrine")
    regs = registers.ids(root / "doctrine")
    data = root / "site" / "data"
    feed_path = data / "feed.geojson"
    if not feed_path.exists():
        return errs + ["site/data/feed.geojson is missing: run collect and build first"]
    doc = json.loads(feed_path.read_text(encoding="utf-8"))
    errs += [f"feed header: {std}: {msg}" for std, sev, msg in check_header(doc) if sev == "error"]
    for feat in doc.get("features", []):
        p = feat.get("properties") or {}
        for std, sev, msg in contract.check(feat, regs):
            if sev == "error":
                errs.append(f"{p.get('id', '?')}: {std}: {msg}")
        if p.get("kind") != "observation" or p.get("tier") not in ("routine", "anomaly"):
            errs.append(f"{p.get('id')}: this slice publishes observations only, tier routine or anomaly")
        # The tier must be what the thresholds say (feed.rule), and the event ladder member what feed.corroboration
        # gives, both recomputed from the item's own fields.
        cc0 = (p.get("countries") or [""])[0]
        generated = doc.get("generated_at") or ""
        if p.get("appeal") is not None:
            lane, rec = "ifrc", {"place_context": p.get("place_context"), "country": cc0,
                                 "start_date": p["appeal"].get("start_date")}
        elif p.get("ecdc_event") is not None:
            lane, rec = "ecdc", {}
        elif p.get("severity") is not None:
            lane, rec = "severity", {"severity": p["severity"], "country": cc0}
        elif p.get("food_prices") is not None:
            lane, rec = "foodprices", {"food_prices": p["food_prices"], "country": cc0}
            if p["food_prices"].get("level") != feed.ind5(p["food_prices"]):
                errs.append(f"{p.get('id')}: food_prices.level does not match the RL-IND-5 thresholds")
            if foodprices.hold(p["food_prices"]) != p["food_prices"] or \
                    (p["food_prices"].get("change") is None) != bool(p["food_prices"].get("held")):
                errs.append(f"{p.get('id')}: a food price jump of {foodprices.HOLD_RATIO:g} times or more must be held back")
        elif p.get("plan") is not None:
            lane, rec = "hapi", {"needs": p.get("needs"), "country": cc0, "year": p["plan"].get("year")}
        elif p.get("reports") is not None:
            d = p.get("disaster") or {}
            lane, rec = "reliefweb", {"reports": p["reports"], "record": "disaster" if d else "country",
                                      "disaster_id": d.get("disaster_id"), "country": cc0}
        else:
            lane, rec = "who", {"prior_notices_730_days": (p.get("notice") or {}).get("prior_notices_730_days"),
                                "published_day": ((p.get("sources") or [{}])[0].get("published_at") or "")[:10]}
        hit = feed.rule(lane, rec, generated)
        if (p.get("tier") == "anomaly") != bool(hit):
            errs.append(f"{p.get('id')}: tier {p.get('tier')} does not match the RL-IND-1 to RL-IND-6 thresholds")
        if p.get("corroboration") != feed.corroboration(lane, rec, generated):
            errs.append(f"{p.get('id')}: " + ("an IFRC appeal or WHO notice is verified on its issuer's own report "
                                              "(event ladder, basis official)" if lane in feed.LADDER_LANES else
                                              "a measurement is outside the event ladder: no corroboration member"))
    published = [data / "feed.geojson", data / "snapshot.json"]
    if (data / "ended.geojson").exists():
        published.append(data / "ended.geojson")
    for path in published:   # strict JSON: NaN and Infinity are not JSON, and a browser's JSON.parse refuses them
        try:
            json.loads(path.read_text(encoding="utf-8"), parse_constant=_refuse_constant)
        except ValueError as exc:
            errs.append(f"{path.name}: {exc}")
    feeds_dir = root / "site" / "feeds"
    if feeds_dir.is_dir():   # the subscribable feeds: valid files, and the same terms scan as the data
        from tic_doctrine import feeds as tic_feeds
        errs += [f"feeds: {e}" for e in tic_feeds.check_dir(feeds_dir)]
        published += [p for p in sorted(feeds_dir.rglob("*")) if p.is_file()]
    errs += terms_scan(published)
    return errs


def private_appeals(cmd: str, private: Path, root: Path = ROOT) -> int:
    """archive-full and retire-legacy: the full IFRC appeal records, kept outside every published folder. Prints
    counts only (this repo's logs are public)."""
    legacy = root / "history" / archive.APPEALS_FULL
    private = private.resolve()
    for public in (root / "history", root / "site", root / "site_src"):
        if public.resolve() in [private, *private.parents]:
            print(f"::error::--dir must not be under {public.name}/: the full records are never published")
            return 1
    if cmd == "archive-full":
        snap = json.loads((root / "data" / "snapshot.json").read_text(encoding="utf-8"))
        n = archive.run_full(snap, private, legacy)
        print(f"  private appeals file: {n['appeals']} new lines, {n['legacy']} taken from the old public file")
        return 0
    try:
        k = archive.retire_legacy(private, legacy)
    except RuntimeError as exc:
        print(f"::error::{exc}")
        return 1
    print(f"  old public history/{archive.APPEALS_FULL}: "
          + (f"removed ({k} lines, all in the private copy)" if k else "not present"))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Relief: IFRC appeals, WHO outbreak notices, UN plans and WFP food "
                                             "prices (HDX HAPI), INFORM Severity, ECDC outbreak events and ReliefWeb disasters.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect")
    c.add_argument("--only", nargs="*", choices=LANES)
    sub.add_parser("build")
    sub.add_parser("archive")
    for name in ("archive-full", "retire-legacy"):
        s = sub.add_parser(name)
        s.add_argument("--dir", required=True, help="folder holding the private appeals.jsonl")
    sub.add_parser("check")
    args = ap.parse_args(argv)
    if args.cmd == "collect":
        snap = collect(only=args.only)
        for lane, st in snap["lanes"].items():
            extra = f" ({st.get('error')})" if st.get("status") == "failed" else ""
            print(f"  {lane:9s} {st.get('status')} {st.get('items', '')}"
                  f"{' [last good copy]' if st.get('from_previous') else ''}{extra}")
        return 0 if any(s.get("status") == "ok" for s in snap["lanes"].values()) else 1
    if args.cmd == "archive":
        snap = json.loads((ROOT / "data" / "snapshot.json").read_text(encoding="utf-8"))
        for name, k in archive.run(snap, ROOT / "history").items():
            shown = archive.APPEALS_INDEX if name == "appeals" else f"{name}.jsonl"
            print(f"  history/{shown}: {k} new lines")
        return 0
    if args.cmd in ("archive-full", "retire-legacy"):
        return private_appeals(args.cmd, Path(args.dir))
    if args.cmd == "build":
        print(f"Built site/ ({len(build_site(ROOT))} files).")
        return 0
    if args.cmd == "check":
        errs = check_all(ROOT)
        for e in errs[:60]:
            print("  -", e)
        print(f"Relief check: {'PASS' if not errs else f'FAIL ({len(errs)} problems)'}")
        return 1 if errs else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
