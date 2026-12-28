"""What Relief publishes and commits: the site files a build writes, and the history/ files committed by the update
run. Strict JSON (no NaN or Infinity, which a browser's JSON.parse refuses), required keys, sane ranges, timestamps
that parse, and counts that match what was read. Offline, standard library.

    python -m unittest discover -s tests
"""
from __future__ import annotations

import gzip
import json
import math
import re
import shutil
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "doctrine" / "kit" / "python"))
sys.path.insert(0, str(ROOT / "tests"))

import importlib.util  # noqa: E402

from relief import archive, feed  # noqa: E402
from test_relief import KEYS, NOW, getter  # noqa: E402

_spec = importlib.util.spec_from_file_location("relief_cli_published", ROOT / "tools" / "relief.py")
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)

HIST = ROOT / "history"
STAMP = "%Y-%m-%dT%H:%M:%SZ"
LANE_IDS = {s["id"] for s in feed.SOURCES.values()}


def strict(text: str):
    """json.loads that refuses NaN, Infinity and -Infinity, as JSON.parse in a browser does."""
    def refuse(name):
        raise ValueError(f"non-standard JSON constant {name}")
    return json.loads(text, parse_constant=refuse)


def is_stamp(s) -> bool:
    try:
        datetime.strptime(s, STAMP)
        return True
    except (TypeError, ValueError):
        return False


def numbers(obj, path=""):
    """Every (path, number) in a JSON value."""
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        yield path, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield from numbers(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from numbers(v, f"{path}[{i}]")


class BuiltSite(unittest.TestCase):
    """A build from the recorded replies writes every file the site needs, and nothing in it is malformed."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        for part in ("doctrine", "site_src"):
            shutil.copytree(ROOT / part, cls.tmp / part)
        cls.snap = cli.collect(cls.tmp, getter=getter, now=NOW, keys=KEYS)
        cls.files = cli.build_site(cls.tmp)
        cls.site = cls.tmp / "site"
        cls.feed_text = (cls.site / "data" / "feed.geojson").read_text(encoding="utf-8")
        cls.page_text = (cls.site / "data" / "snapshot.json").read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_expected_files_are_written(self):
        for rel in ("index.html", "404.html", "app.js", "style.css", "_headers", "data/feed.geojson",
                    "data/snapshot.json", "doctrine/method.md"):
            p = self.site / rel
            self.assertTrue(p.is_file() and p.stat().st_size > 0, rel)
        for p in (ROOT / "site_src").rglob("*"):
            if p.is_file():
                rel = p.relative_to(ROOT / "site_src").as_posix()
                if p.suffix == ".png":
                    self.assertEqual((self.site / rel).read_bytes(), p.read_bytes(), rel)
                    continue
                self.assertEqual((self.site / rel).read_text(encoding="utf-8"), p.read_text(encoding="utf-8"), rel)
        self.assertEqual(set(self.files), {p.relative_to(self.site).as_posix() for p in self.site.rglob("*") if p.is_file()})

    def test_files_the_page_fetches_exist(self):
        app = (self.site / "app.js").read_text(encoding="utf-8")
        for rel in set(re.findall(r"""fetch\(\s*["']([^"']+)["']""", app)):
            self.assertTrue((self.site / rel.lstrip("/")).is_file(), rel)

    def test_published_json_is_strict(self):
        for name, text in (("feed.geojson", self.feed_text), ("snapshot.json", self.page_text)):
            strict(text)
            for path, x in numbers(json.loads(text)):
                self.assertTrue(math.isfinite(x), f"{name}{path}")

    def test_no_record_is_dropped_between_snapshot_and_site(self):
        records = cli.all_records(self.snap)
        current = [r for r in records if not r.get("past_end_date")]
        doc, page = strict(self.feed_text), strict(self.page_text)
        ids = [f["properties"]["id"] for f in doc["features"]]
        self.assertEqual(len(ids), len(set(ids)), "feed ids are unique")
        self.assertEqual(sorted(ids), sorted(feed.item_id(r["key"]) for r in current))
        self.assertEqual(len(page["items"]), len(records))
        self.assertEqual({i["id"] for i in page["items"] if i["in_feed"]}, set(ids))
        for lane in cli.LANES:
            self.assertEqual(page["lanes"][lane]["items"], len(self.snap["records"][lane]), lane)
            self.assertNotIn("fetches", page["lanes"][lane])

    def test_feed_header_and_health(self):
        doc = strict(self.feed_text)
        self.assertEqual((doc["type"], doc["program"], doc["method_version"]), ("FeatureCollection", "relief", feed.METHOD))
        self.assertTrue(is_stamp(doc["generated_at"]))
        self.assertEqual(set(doc["health"]), LANE_IDS)
        for k, h in doc["health"].items():
            self.assertIn(h["state"], ("up", "failing"), k)
            for f in ("last_ok", "checked_at", "data_as_of"):
                self.assertTrue(h[f] is None or is_stamp(h[f]), f"{k}.{f}")

    def test_items_have_sane_values(self):
        doc = strict(self.feed_text)
        for f in doc["features"]:
            p = f["properties"]
            iid = p["id"]
            for k in ("published_at", "data_as_of", "event_start", "event_end"):
                if k in p:
                    self.assertTrue(is_stamp(p[k]), f"{iid}.{k}={p[k]!r}")
            self.assertLessEqual(p["data_as_of"], doc["generated_at"], iid)
            self.assertTrue(p["countries"] == [] or all(re.fullmatch(r"[A-Z]{2}", c) for c in p["countries"]), iid)
            g = f["geometry"]
            if g is None:
                self.assertEqual(p["precision_class"], "none", iid)
                continue
            pts = [g["coordinates"]] if g["type"] == "Point" else g["coordinates"]
            self.assertIn(g["type"], ("Point", "MultiPoint"), iid)
            self.assertEqual(len(pts), len(set(map(tuple, pts))) if g["type"] == "MultiPoint" else 1, iid)
            for lon, lat in pts:
                self.assertTrue(-180 <= lon <= 180 and -90 <= lat <= 90, f"{iid} {lon},{lat}")
            for path, x in numbers(p):
                leaf = path.rsplit(".", 1)[-1]
                if leaf in ("tail_probability", "coverage_fraction"):
                    self.assertTrue(0 <= x <= 1, f"{iid}{path}={x}")
                elif leaf.endswith("_change"):
                    continue    # a change against last year may be negative
                elif leaf.startswith(("amount_", "requirements_", "funding_", "people_", "reports_", "funded_share")):
                    self.assertGreaterEqual(x, 0, f"{iid}{path}")

    def test_check_refuses_a_non_finite_number(self):
        """A non-finite number that reaches a record is written by build as NaN or Infinity, which is not JSON.
        check refuses it (ifrc.record already reads GO's NaN and infinite amounts as missing)."""
        tmp = Path(tempfile.mkdtemp())
        try:
            for part in ("doctrine", "site_src"):
                shutil.copytree(ROOT / part, tmp / part)
            snap = json.loads(json.dumps(self.snap))
            rec = next(r for r in snap["records"]["ifrc"] if not r.get("past_end_date"))
            rec["amount_funded_chf"] = float("nan")
            cli.build_site(tmp, snapshot=snap)
            self.assertTrue(cli.check_all(tmp), "check passed a feed holding NaN")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


def jsonl(path: Path) -> list[dict]:
    return [strict(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


class CommittedHistory(unittest.TestCase):
    """The history/ files the update run commits. A hand edit, a merge that mangles a line, or a writer that changes
    the format would make the next run append every row again or lose track of what it has; these catch it."""

    RECORD_FILES = ("who-notices.jsonl", "funding.jsonl", "reliefweb-counts.jsonl")

    def test_record_files_are_well_formed(self):
        for name in self.RECORD_FILES:
            rows = jsonl(HIST / name)
            self.assertTrue(rows, name)
            for i, r in enumerate(rows, 1):
                where = f"{name}:{i}"
                self.assertEqual(set(r), {"id", "seen_at", "hash", "record"}, where)
                self.assertTrue(is_stamp(r["seen_at"]), where)
                self.assertEqual(r["hash"], archive.digest(r["record"]), f"{where}: hash does not match its record")

    def test_appeals_index_is_well_formed(self):
        rows = jsonl(HIST / archive.APPEALS_INDEX)
        self.assertTrue(rows)
        for i, r in enumerate(rows, 1):
            where = f"{archive.APPEALS_INDEX}:{i}"
            self.assertIn(set(r), ({"id", "seen_at", "hash", "url"}, {"id", "seen_at", "hash", "url", "regional"}), where)
            self.assertTrue(is_stamp(r["seen_at"]), where)
            self.assertRegex(r["hash"], r"^[0-9a-f]{16}$", where)
            self.assertTrue(r["url"] is None or r["url"].startswith("https://go.ifrc.org/"), where)

    def test_no_row_repeats_the_line_before_it_for_its_id(self):
        for name in self.RECORD_FILES + (archive.APPEALS_INDEX,):
            last: dict[str, str] = {}
            for i, r in enumerate(jsonl(HIST / name), 1):
                self.assertNotEqual(last.get(r["id"]), r["hash"], f"{name}:{i} repeats {r['id']} unchanged")
                last[r["id"]] = r["hash"]

    def test_weekly_counts_once_per_week(self):
        rows = jsonl(HIST / "reliefweb-counts.jsonl")
        ids = [r["id"] for r in rows]
        self.assertEqual(len(ids), len(set(ids)))
        for r in rows:
            self.assertRegex(r["id"], r"^\d{4}-W\d{2}$")
            for c in r["record"]["countries"]:
                self.assertRegex(c["country"], r"^[A-Z]{2}$")
                self.assertGreaterEqual(min(c["reports_last_7_days"], c["reports_in_baseline"]), 0)

    def test_appeal_counts_add_up_and_are_indexed(self):
        c = strict((HIST / archive.APPEALS_COUNTS).read_text(encoding="utf-8"))
        self.assertTrue(is_stamp(c["as_of"]))
        total = sum(n for k in ("by_country_start_year", "regional_by_recorded_country_start_year")
                    for v in c[k].values() for n in v.values())
        self.assertEqual(total, c["appeals"])
        indexed = {r["id"] for r in jsonl(HIST / archive.APPEALS_INDEX)}
        self.assertGreaterEqual(len(indexed), c["appeals"], "every appeal counted has an index line")

    def test_state_is_well_formed(self):
        st = strict((HIST / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(st["format"], "tic-history/1")
        for k in ("since", "updated_at"):
            self.assertTrue(is_stamp(st[k]), k)
        self.assertTrue(all(is_stamp(v) for v in st["recently_ended"].values()))
        self.assertTrue(st["open"])
        for key, e in st["open"].items():
            p = e["item"]["properties"]
            self.assertIn(key, (p.get("subject_id"), p["id"]), key)
            self.assertEqual(p["program"], "relief", key)
            self.assertIn(e["lane"], LANE_IDS, f"{key}: lane the health record does not name, so it can never end")
            self.assertTrue(is_stamp(e["first_seen"]) and is_stamp(e["last_seen"]), key)
            self.assertLessEqual(e["first_seen"], e["last_seen"], key)
            self.assertLessEqual(e["last_seen"], st["updated_at"], key)

    def test_log_is_well_formed(self):
        files = sorted((HIST / "log").glob("*/*/*.jsonl*"))
        self.assertTrue(files)
        plain = [p for p in files if p.suffix == ".jsonl"]
        closed = [p for p in files if p.suffix == ".gz"]
        day = lambda p: p.relative_to(HIST / "log").as_posix()[:10]  # noqa: E731
        if plain and closed:
            self.assertLess(max(day(p) for p in closed), min(day(p) for p in plain), "a past day was not closed")
        n = 0
        for p in files:
            text = gzip.decompress(p.read_bytes()).decode("utf-8") if p.suffix == ".gz" else p.read_text(encoding="utf-8")
            for i, s in enumerate(text.splitlines(), 1):
                if not s.strip():
                    continue
                x, where = strict(s), f"{p.relative_to(HIST).as_posix()}:{i}"
                n += 1
                self.assertEqual((x["format"], x["program"]), ("tic-history/1", "relief"), where)
                self.assertIn(x["change"], ("new", "changed", "edited", "ended"), where)
                self.assertTrue(is_stamp(x["at"]), where)
                if x["change"] == "edited":
                    # An edit line carries only what changed, not the full item (kit history-log doc).
                    self.assertNotIn("item", x, where)
                    self.assertTrue(x.get("fields") or x.get("removed") or x.get("geometry"), where)
                else:
                    self.assertEqual(x["id"], x["item"]["properties"]["id"], where)
                self.assertIn(x["lane"], LANE_IDS, where)
        self.assertGreater(n, 0)


if __name__ == "__main__":
    unittest.main()
