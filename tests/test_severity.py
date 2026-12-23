"""The INFORM Severity lane (relief/severity.py) and RL-IND-6. Offline, standard library.

    python -m unittest discover -s tests
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "doctrine" / "kit" / "python"))
sys.path.insert(0, str(ROOT / "tests"))

from relief import feed, severity  # noqa: E402
from test_relief import KEYS, NOW, getter  # noqa: E402
from tic_doctrine import contract, registers  # noqa: E402
from xlsx_fixture import workbook  # noqa: E402

_spec = importlib.util.spec_from_file_location("relief_cli_sev", ROOT / "tools" / "relief.py")
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)
FIX = ROOT / "tests" / "fixtures"


def country(iso3, score, **kw):
    return {"crisis_id": f"{iso3}001", "name": f"Crisis in {iso3}", "country_name": iso3, "iso3": iso3,
            "drivers": "Conflict/ Violence,Floods", "score": score, "category": 4, "trend": "Stable",
            "reliability": "High", "last_updated": 46365, **kw}


def month(m, rows, scale="1-10"):
    """(resource, scale, rows) as the lane hands them to build(), from a workbook written and read back."""
    sc, parsed = severity.parse(workbook(m, rows, scale=scale))
    return ({"month": m, "id": f"r-{m}", "url": f"https://data.humdata.org/dataset/x/{m}.xlsx",
             "modified": f"{m}-20T10:00:00", "name": f"{m.replace('-', '')} INFORM Severity"}, sc, parsed)


def year(scores: dict[str, list[float]], latest="2026-12", scale="1-10", old_scale=None):
    """Thirteen months, newest first: scores[iso3] lists the oldest month's score first (None: not in that month)."""
    y, mo = int(latest[:4]), int(latest[5:])
    months = []
    for back in range(13):
        k = y * 12 + mo - 1 - back
        months.append(f"{k // 12:04d}-{k % 12 + 1:02d}")
    out = []
    for i, m in enumerate(months):
        rows = [country(c, v[12 - i]) for c, v in scores.items() if v[12 - i] is not None]
        out.append(month(m, rows, scale=(old_scale if old_scale and i == 12 else scale)))
    return out


class Parse(unittest.TestCase):
    def test_reads_scale_and_rows(self):
        scale, rows = severity.parse((FIX / "inform_severity_202612.xlsx").read_bytes())
        self.assertEqual(scale, "1-10")
        af = next(r for r in rows if r["iso3"] == "AFG")
        self.assertEqual((af["country"], af["crisis_id"], af["score"], af["category"], af["category_name"]),
                         ("AF", "AFG001", 9.1, 5, "Very High"))
        self.assertEqual(af["last_updated"], "2026-12-09")
        self.assertIn("Floods", af["drivers"])

    def test_old_scale_is_read(self):
        self.assertEqual(severity.parse((FIX / "inform_severity_202512.xlsx").read_bytes())[0], "1-5")

    def test_missing_sheet_or_column_fails(self):
        with self.assertRaises(ValueError):
            severity.parse(workbook("2026-12", [country("SDN", 9)], sheet="Other"))

    def test_newest_workbook_per_month(self):
        pkg = {"resources": [
            {"id": "a", "name": "202611 INFORM Severity - November 2026.xlsx", "url": "https://x/a.xlsx",
             "last_modified": "2026-12-01T00:00:00"},
            {"id": "b", "name": "202611 INFORM Severity - November 2026.xlsx", "url": "https://x/b.xlsx",
             "last_modified": "2026-12-09T00:00:00"},
            {"id": "c", "name": "202612 INFORM Severity - December 2026.xlsx", "url": "https://x/c.xlsx",
             "last_modified": "2026-12-21T00:00:00"},
            {"id": "d", "name": "Methodology.pdf", "url": "https://x/d.pdf", "last_modified": "2026-12-21T00:00:00"}]}
        got = severity.monthly_resources(pkg)
        self.assertEqual([(r["month"], r["id"]) for r in got], [("2026-12", "c"), ("2026-11", "b")])
        self.assertNotEqual(severity.fingerprint(got), severity.fingerprint(got[:1]))


class Rule(unittest.TestCase):
    def rec(self, scores, **kw):
        recs, extra = severity.build(year(scores, **kw), "cc-by", None)
        return {r["country"]: r for r in recs}, extra

    def test_above_the_year_and_at_least_six(self):
        got, _ = self.rec({"BGD": [6.8] * 12 + [7.0], "CMR": [8.2] * 12 + [8.2], "BEN": [4.0] * 12 + [5.0]})
        self.assertTrue(feed.ind6(got["BD"]["severity"]), "7.0 above a year's high of 6.8")
        self.assertFalse(feed.ind6(got["CM"]["severity"]), "equal to the year's high is not higher")
        self.assertFalse(feed.ind6(got["BJ"]["severity"]), "below 6")
        hit = feed.rule("severity", got["BD"], NOW)
        self.assertEqual(hit["indicator"], "RL-IND-6")
        self.assertEqual(hit["baseline_ref"]["window"], "2025-12 to 2026-11")

    def test_months_on_another_scale_are_not_compared(self):
        # December 2025 on the 1-5 scale: its 4.5 would otherwise look low; it must simply not count.
        got, extra = self.rec({"BGD": [3.4] + [6.8] * 11 + [7.0]}, old_scale="1-5")
        sv = got["BD"]["severity"]
        self.assertEqual((sv["past_months"], sv["past_max"]), (11, 6.8))
        self.assertEqual(extra["months_other_scale"], ["2025-12"])
        self.assertTrue(feed.ind6(sv))

    def test_needs_six_scored_months(self):
        got, _ = self.rec({"SDN": [None] * 7 + [6.0] * 5 + [9.0]})
        self.assertEqual(got["SD"]["severity"]["past_months"], 5)
        self.assertFalse(feed.ind6(got["SD"]["severity"]))

    def test_latest_scale_must_be_ten(self):
        self.assertFalse(feed.ind6({"score": 9.0, "scale": "1-5", "past": {f"m{i}": 1.0 for i in range(12)}}))

    def test_closed_licence_publishes_nothing(self):
        with self.assertRaises(ValueError):
            severity.build(year({"BGD": [6.8] * 13}), "cc-by-nc", None)


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for part in ("doctrine", "site_src"):
            shutil.copytree(ROOT / part, self.tmp / part)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_items_pass_contract_and_check(self):
        snap = cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS)
        self.assertEqual(snap["lanes"]["severity"]["status"], "ok")
        self.assertEqual(snap["extra"]["severity"]["months_other_scale"], ["2025-12"])
        cli.build_site(self.tmp)
        self.assertEqual(cli.check_all(self.tmp), [])
        doc = json.loads((self.tmp / "site" / "data" / "feed.geojson").read_text(encoding="utf-8"))
        regs = registers.ids(self.tmp / "doctrine")
        sev = [f["properties"] for f in doc["features"] if f["properties"]["id"].startswith("RL-SEV-")]
        self.assertEqual(len(sev), len(snap["records"]["severity"]))
        for f in doc["features"]:
            if f["properties"]["id"].startswith("RL-SEV-"):
                self.assertEqual([m for _, s, m in contract.check(f, regs) if s == "error"], [],
                                 f["properties"]["id"])
        # The recorded December 2026: Bangladesh, Cameroon and Ecuador each 0.1 above their year's high.
        hits = sorted(p["countries"][0] for p in sev if p["tier"] == "anomaly")
        self.assertEqual(hits, ["BD", "CM", "EC"])
        bd = next(p for p in sev if p["countries"] == ["BD"])
        self.assertEqual((bd["signal"]["value"], bd["signal"]["expected"]), (7.0, 6.9))
        self.assertIn("ACAPS", bd["sources"][0]["publisher"])
        self.assertNotIn("corroboration", bd)
        self.assertTrue((self.tmp / "site" / "feeds" / "lane" / "sev.xml").exists())

    def test_unchanged_list_reuses_the_last_read(self):
        first = cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS, only=["severity"])
        seen = []

        def counting(url, timeout):
            seen.append(url)
            return getter(url, timeout)
        snap = cli.collect(self.tmp, getter=counting, now=NOW, keys=KEYS, only=["severity"])
        self.assertEqual(snap["lanes"]["severity"]["status"], "ok")
        self.assertTrue(snap["extra"]["severity"]["reused_last_read"])
        self.assertFalse([u for u in seen if u.endswith(".xlsx")], "no workbook read again")
        self.assertEqual(snap["records"]["severity"], first["records"]["severity"])

    def test_check_fails_a_wrong_tier(self):
        cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS)
        cli.build_site(self.tmp)
        path = self.tmp / "site" / "data" / "feed.geojson"
        doc = json.loads(path.read_text(encoding="utf-8"))
        f = next(f for f in doc["features"] if f["properties"]["id"].startswith("RL-SEV-")
                 and f["properties"]["tier"] == "anomaly")
        f["properties"]["severity"]["score"] = 5.0
        path.write_text(json.dumps(doc), encoding="utf-8")
        self.assertTrue(any("RL-IND-6" in e for e in cli.check_all(self.tmp)))


if __name__ == "__main__":
    unittest.main()
