"""The burst model behind RL-IND-4, and the published figures on how often the rules mark something."""
import json
import re
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from relief import feed, ifrc, methodpage, reliefweb, validation  # noqa: E402
from test_site_page import outline  # noqa: E402

DOC = json.loads((ROOT / "doctrine" / "validation.json").read_text(encoding="utf-8"))
MD = (ROOT / "doctrine" / "validation.md").read_text(encoding="utf-8")
WEEKS = [json.loads(ln) for ln in (ROOT / "history" / "reliefweb-counts.jsonl").read_text(encoding="utf-8").splitlines()]


class BurstTail(unittest.TestCase):
    def test_mean_and_variance_are_the_ones_stated(self):
        for mean in (0.4, 3.75, 38.7):
            at = [reliefweb.burst_tail(k, mean) for k in range(600)]
            p = [a - b for a, b in zip(at, at[1:])]
            m = sum(k * x for k, x in enumerate(p))
            v = sum((k - m) ** 2 * x for k, x in enumerate(p))
            self.assertAlmostEqual(m, mean, places=4)
            self.assertAlmostEqual(v / m, reliefweb.SPREAD, places=3)

    def test_it_nears_poisson_as_the_spread_nears_one(self):
        for k, mean in ((3, 1.0), (16, 3.75), (30, 21.0)):
            self.assertAlmostEqual(reliefweb.burst_tail(k, mean, 1.00001), ifrc.poisson_tail(k, mean), places=4)

    def test_edges(self):
        self.assertEqual(reliefweb.burst_tail(0, 5.0), 1.0)
        self.assertEqual(reliefweb.burst_tail(10, 0.0), 0.0)     # nothing before: 10 reports in a first week are marked
        self.assertTrue(0 <= reliefweb.burst_tail(900, 300.0) < 1e-6)

    def test_a_burst_is_rarer_under_poisson(self):
        """21 reports against 11.3 a week was marked by the Poisson tail; 16 against 3.75 stays marked, less extreme."""
        self.assertLess(ifrc.poisson_tail(21, 136 / 12), feed.IND4_P)
        self.assertFalse(feed.ind4(reliefweb.attention(21, 136)))
        rep = reliefweb.attention(16, 45)
        self.assertTrue(feed.ind4(rep))
        self.assertGreater(rep["tail_probability"], 0.005)
        self.assertEqual(rep["spread"], reliefweb.SPREAD)


class Figures(unittest.TestCase):
    def test_the_archive_reproduces_the_reports_figures(self):
        got = validation.reports_check(WEEKS, DOC["RL-IND-4"]["weeks"][-1])
        self.assertEqual(got, DOC["RL-IND-4"])
        self.assertEqual(reliefweb.SPREAD, round(got["countries"]["spread"], 1))

    def test_weeks_whose_windows_overlap_are_left_out(self):
        self.assertNotIn("2026-W48", DOC["RL-IND-4"]["weeks"])
        self.assertEqual(len(DOC["RL-IND-4"]["weeks"]), 6)

    def test_quarter_ends(self):
        q = validation.quarter_ends(date(2025, 9, 30), date(2026, 6, 30))
        self.assertEqual([d.isoformat() for d in q], ["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30"])

    def test_appeals_backtest_counts_a_cluster_once_per_quarter(self):
        def rec(i, day, cc="XX"):
            return {"start_date": day, "country": cc, "emergency_id": str(i), "appeal_id": str(i)}
        quiet = [rec(i, f"{y}-02-01", "YY") for i, y in enumerate(range(2016, 2026))]
        burst = [rec(100, "2018-02-01")] + [rec(101 + i, f"2026-05-0{i + 1}") for i in range(3)]
        got = validation.appeals_backtest(quiet + burst, date(2026, 6, 30), first=date(2026, 3, 31))
        self.assertEqual((got["quarter_ends"], got["country_quarters"], got["flags"]), (2, 4, 1))
        self.assertGreater(got["expected_by_chance"], -0.001)

    def test_notices_rate(self):
        def rec(day, cc, title="Cholera - X"):
            return {"published_day": day, "countries": cc, "title": title}
        got = validation.notices_rate([rec("2022-01-01", ["AA"]), rec("2024-02-01", ["BB"]), rec("2024-03-01", ["BB"]),
                                       rec("2024-04-01", []), rec("2027-01-01", ["CC"])], date(2026, 12, 28))
        self.assertEqual((got["notices"], got["met"]), (2, 1))


class Page(unittest.TestCase):
    def test_the_text_gives_the_scripts_figures(self):
        text = re.sub(r"\s+", " ", MD.replace("**", ""))
        a, n, r = DOC["RL-IND-1"], DOC["RL-IND-2"], DOC["RL-IND-4"]
        for want in (f"all {a['quarter_ends']} quarters", f"{a['country_quarters']:,} country-quarters",
                     f"marked {a['flags']} of them", f"about {a['expected_by_chance']} if each",
                     f"{n['notices']} of them named", f"{n['met']} of the {n['notices']} met",
                     f"{r['countries']['spread']} times as much", "between {} and {}".format(*r["spread_leaving_one_week_out"]),
                     f"at {r['disasters']['spread']}, but it rests on only {r['disasters']['busy_cases']} busy"):
            self.assertIn(want, text)
        for kind, unit in (("countries", "country-weeks"), ("disasters", "disaster-weeks")):
            old, new, name = r[kind]["poisson"], r[kind]["burst"], kind.capitalize()
            self.assertRegex(text, rf"{name}, old model: {old['flags']} marks? in {r[kind]['cases']} {unit}, and about "
                                   rf"{re.escape(str(old['expected_by_chance']))} expected")
            self.assertRegex(text, rf"{name}, new model: {new['flags']} marks? in the same weeks, and about "
                                   rf"{re.escape(str(new['expected_by_chance']))} expected")

    def test_every_rule_is_covered_and_the_page_is_whole(self):
        for i in json.loads((ROOT / "doctrine" / "indicators.json").read_text(encoding="utf-8"))["indicators"]:
            self.assertIn(i["id"], MD)
        o = outline(methodpage.render(MD, "validation.md"))
        self.assertEqual((o.errors, o.stack), ([], []))
        article = o.by_tag["article"][0]
        for mark in ("**", "`", "]("):
            self.assertNotIn(mark, article)
        hrefs = [a["href"] for t, a in o.tags if t == "a"]
        self.assertIn("validation.md", hrefs)
        self.assertIn("https://github.com/metacog-osint/relief/pull/45", hrefs)


if __name__ == "__main__":
    unittest.main()
