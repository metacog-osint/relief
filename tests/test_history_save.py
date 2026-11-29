"""History writes never lose rows: the retention archives (relief/archive.py) and the kit's history log and state
(tic_doctrine.history) as Relief's feed drives them. Counts in equal counts out, existing lines are never rewritten,
a damaged file fails loudly, and an item only ends when its own lane was read well. Offline, standard library.

    python -m unittest discover -s tests
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "doctrine" / "kit" / "python"))
sys.path.insert(0, str(ROOT / "tests"))

import importlib.util  # noqa: E402

from relief import archive, feed  # noqa: E402
from test_relief import KEYS, NOW, getter  # noqa: E402
from tic_doctrine import history  # noqa: E402

_spec = importlib.util.spec_from_file_location("relief_cli_history", ROOT / "tools" / "relief.py")
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)

LATER = "2026-11-16T08:00:00Z"


def t(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


class AppendChanged(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.path = self.tmp / "h" / "x.jsonl"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def rows(self):
        return [json.loads(x) for x in self.path.read_text(encoding="utf-8").splitlines()]

    def test_every_distinct_row_is_written_once(self):
        rows = [(f"id{i}", {"v": i, "name": "ünïcode"}) for i in range(250)]
        self.assertEqual(archive.append_changed(self.path, rows, NOW), 250)
        got = self.rows()
        self.assertEqual([r["id"] for r in got], [rid for rid, _ in rows])
        self.assertEqual([r["record"] for r in got], [b for _, b in rows])
        self.assertTrue(all(r["hash"] == archive.digest(r["record"]) and r["seen_at"] == NOW for r in got))

    def test_existing_lines_are_kept_byte_for_byte(self):
        archive.append_changed(self.path, [("a", {"v": 1}), ("b", {"v": 1})], NOW)
        before = self.path.read_bytes()
        self.assertEqual(archive.append_changed(self.path, [("a", {"v": 1}), ("b", {"v": 2}), ("c", {"v": 1})], LATER), 2)
        after = self.path.read_bytes()
        self.assertTrue(after.startswith(before))
        self.assertTrue(after.endswith(b"\n"))
        self.assertEqual([(r["id"], r["record"]["v"]) for r in self.rows()], [("a", 1), ("b", 1), ("b", 2), ("c", 1)])

    def test_a_value_that_returns_is_written_again(self):
        for v, at in ((1, NOW), (2, LATER), (1, "2026-11-16T14:00:00Z")):
            self.assertEqual(archive.append_changed(self.path, [("a", {"v": v})], at), 1)
        self.assertEqual([r["record"]["v"] for r in self.rows()], [1, 2, 1])
        self.assertEqual(archive.last_hashes(self.path), {"a": archive.digest({"v": 1})})

    def test_a_repeated_id_in_one_batch(self):
        n = archive.append_changed(self.path, [("a", {"v": 1}), ("a", {"v": 1}), ("a", {"v": 2})], NOW)
        self.assertEqual(n, 2)
        self.assertEqual([r["record"]["v"] for r in self.rows()], [1, 2])

    def test_nothing_new_leaves_no_file(self):
        self.assertEqual(archive.append_changed(self.path, [], NOW), 0)
        self.assertFalse(self.path.exists())

    def test_digest_ignores_key_order(self):
        self.assertEqual(archive.digest({"a": 1, "b": [1, 2]}), archive.digest({"b": [1, 2], "a": 1}))
        self.assertNotEqual(archive.digest({"a": 1}), archive.digest({"a": 1.5}))

    def test_a_damaged_line_fails_loudly_and_the_file_is_not_truncated(self):
        archive.append_changed(self.path, [("a", {"v": 1})], NOW)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write('{"id": "b", "hash": "x", "rec')          # a write cut off part way
        before = self.path.read_bytes()
        with self.assertRaises(json.JSONDecodeError):
            archive.append_changed(self.path, [("c", {"v": 1})], LATER)
        self.assertEqual(self.path.read_bytes(), before)

    def test_blank_lines_are_ignored(self):
        archive.append_changed(self.path, [("a", {"v": 1})], NOW)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write("\n\n")
        self.assertEqual(archive.append_changed(self.path, [("a", {"v": 1})], LATER), 0)


class ArchiveRunCounts(unittest.TestCase):
    """archive.run on a collected snapshot: one line per distinct row, so nothing read is missing from history/."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        for part in ("doctrine", "site_src"):
            shutil.copytree(ROOT / part, cls.tmp / part)
        cls.snap = cli.collect(cls.tmp, getter=getter, now=NOW, keys=KEYS)
        cls.hist = cls.tmp / "history"
        cls.n = archive.run(cls.snap, cls.hist)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def lines(self, name):
        return [json.loads(x) for x in (self.hist / name).read_text(encoding="utf-8").splitlines()]

    def test_counts_in_equal_counts_out(self):
        arc = self.snap["archive"]
        self.assertEqual(self.n["appeals"], len({r["appeal_id"] for r in arc["ifrc"]}))
        self.assertEqual(self.n["who-notices"], len({r["key"] for r in arc["who"]}))
        funding_ids = {f"{r['appeal_code']}:{r['country']}:{r.get('year')}" for r in self.snap["records"]["hapi"]}
        self.assertEqual(len(funding_ids), len(self.snap["records"]["hapi"]), "funding ids are unique per record")
        self.assertEqual(self.n["funding"], len(funding_ids))
        self.assertEqual(self.n["reliefweb-counts"], 1)
        for name, k in (("appeals-index.jsonl", "appeals"), ("who-notices.jsonl", "who-notices"),
                        ("funding.jsonl", "funding"), ("reliefweb-counts.jsonl", "reliefweb-counts")):
            self.assertEqual(len(self.lines(name)), self.n[k], name)

    def test_weekly_counts_keep_every_country_and_disaster(self):
        row = self.lines("reliefweb-counts.jsonl")[0]
        self.assertEqual(len(row["record"]["countries"]), len(self.snap["extra"]["reliefweb"]["countries"]))
        dis = [r for r in self.snap["records"]["reliefweb"] if r.get("record") == "disaster"]
        self.assertEqual(len(row["record"]["disasters"]), len(dis))
        y, w, _ = t(NOW).isocalendar()
        self.assertEqual(row["id"], f"{y}-W{w:02d}")

    def test_appeal_counts_add_up(self):
        c = json.loads((self.hist / archive.APPEALS_COUNTS).read_text(encoding="utf-8"))
        total = sum(n for k in ("by_country_start_year", "regional_by_recorded_country_start_year")
                    for v in c[k].values() for n in v.values())
        self.assertEqual(total, c["appeals"])
        self.assertEqual(c["appeals"], len(self.snap["archive"]["ifrc"]))


class KitHistoryWithReliefFeed(unittest.TestCase):
    """The kit's history step on Relief's own feed, as the update workflow runs it."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for part in ("doctrine", "site_src"):
            shutil.copytree(ROOT / part, self.tmp / part)
        self.hist = self.tmp / "history"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build(self, snap=None):
        cli.build_site(self.tmp, snapshot=snap)
        return json.loads((self.tmp / "site" / "data" / "feed.geojson").read_text(encoding="utf-8"))

    def run_history(self, doc, at):
        return history.run(doc, self.hist, t(at), doc.get("health"), fill=True)

    def test_every_item_lane_is_named_by_the_health_record(self):
        cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS)
        doc = self.build()
        lanes = {history.lane(f) for f in doc["features"]}
        self.assertEqual(lanes, {s["id"] for s in feed.SOURCES.values()})
        self.assertLessEqual(lanes, set(doc["health"]), "an item whose lane health does not name can never end")
        self.assertEqual(history.lanes_ok(doc["health"]), lanes, "every lane read well this run counts as read")

    def test_first_run_logs_every_item_and_state_keeps_them_all(self):
        cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS)
        doc = self.build()
        lines = self.run_history(doc, NOW)
        ids = [f["properties"]["id"] for f in doc["features"]]
        self.assertEqual(len(ids), len(set(ids)), "feed ids are unique")
        self.assertEqual(sorted(x["id"] for x in lines if x["change"] == "new"), sorted(ids))
        state = history.load_state(self.hist)
        self.assertEqual(set(state["open"]), set(ids))
        self.assertEqual(len(history.read_days(self.hist, NOW[:10], NOW[:10])), len(lines),
                         "every line returned is on disk")
        # state.json round trip: what is saved is what is loaded
        history.save_state(self.hist, state)
        self.assertEqual(history.load_state(self.hist), state)

    def test_same_feed_again_ends_nothing(self):
        cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS)
        self.run_history(self.build(), NOW)
        snap = cli.collect(self.tmp, getter=getter, now=LATER, keys=KEYS)
        lines = self.run_history(self.build(snap), LATER)
        self.assertEqual([x for x in lines if x["change"] == "ended"], [])

    def test_a_failed_lane_ends_none_of_its_items(self):
        cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS)
        first = self.build()
        self.run_history(first, NOW)
        who_ids = {f["properties"]["id"] for f in first["features"] if history.lane(f) == "who-don"}
        self.assertTrue(who_ids)

        def who_down(url, timeout):
            if "who.int/api" in url:
                raise OSError("network down")
            return getter(url, timeout)
        snap = cli.collect(self.tmp, getter=who_down, now=LATER, keys=KEYS)
        # even with the lane's items gone from the feed (no earlier copy kept), none may end
        snap["records"]["who"] = []
        lines = self.run_history(self.build(snap), LATER)
        self.assertEqual({x["id"] for x in lines if x["change"] == "ended"} & who_ids, set())
        self.assertLessEqual(who_ids, set(history.load_state(self.hist)["open"]))

    def test_an_item_that_leaves_a_lane_read_well_ends_once_with_its_last_version(self):
        snap = cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS)
        first = self.build(snap)
        self.run_history(first, NOW)
        gone = snap["records"]["hapi"].pop(0)
        gone_id = feed.item_id(gone["key"])
        snap["generated_at"] = LATER
        for st in snap["lanes"].values():
            st["fetched_at"] = LATER
        lines = self.run_history(self.build(snap), LATER)
        ended = [x for x in lines if x["change"] == "ended"]
        self.assertEqual([x["id"] for x in ended], [gone_id])
        self.assertEqual(ended[0]["item"]["properties"]["id"], gone_id)
        coll = history.ended_collection(self.hist, history.load_state(self.hist), t(LATER), program="relief")
        self.assertEqual([f["properties"]["id"] for f in coll["features"]], [gone_id])

    def test_an_empty_feed_with_no_health_ends_nothing(self):
        cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS)
        doc = self.build()
        self.run_history(doc, NOW)
        n = len(history.load_state(self.hist)["open"])
        lines = history.run({"type": "FeatureCollection", "features": []}, self.hist, t(LATER), None)
        self.assertEqual(lines, [])
        self.assertEqual(len(history.load_state(self.hist)["open"]), n)


if __name__ == "__main__":
    unittest.main()
