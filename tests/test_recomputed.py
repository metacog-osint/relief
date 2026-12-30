"""Published figures that an independent rebuild from the same sources found wrong (29 Dec 2026), one class each.

    python -m unittest tests.test_recomputed
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "doctrine" / "kit" / "python", ROOT / "tests"):
    sys.path.insert(0, str(p))

from relief import feed, foodprices, hapi, ifrc  # noqa: E402
from test_foodprices import LIC, RES, series  # noqa: E402
from test_relief import cli  # noqa: E402

REGIONAL, OWN = "Regional response plan", "Humanitarian needs and response plan"
SUDAN = "Sudan Emergency: Regional Refugee Response Plan "


def plan(code, iso3, usd, funded, year=2026, kind=REGIONAL, name=None, start=None, end=None, rid="r"):
    return {"resource_hdx_id": rid, "appeal_code": code, "appeal_name": name or code, "appeal_type": kind,
            "requirements_usd": usd, "funding_usd": funded, "location_code": iso3,
            "reference_period_start": f"{start or f'{year}-01-01'}T00:00:00",
            "reference_period_end": f"{end or f'{year}-12-31'}T23:59:59"}


def build(rows, day, licences=None):
    return hapi.build(rows, [], [{"resource_hdx_id": "r", "dataset_hdx_stub": "s"}], licences or {"s": "cc-by"},
                      date.fromisoformat(day))


class CountriesInARegionalPlan(unittest.TestCase):
    """OCHA lists a country in a regional plan with the requirement stated for the region only."""
    ROWS = [plan("RREG26d", "EGY", None, 49e6, name=SUDAN + "2026"), plan("RREG26d", "ETH", None, 107e6, name=SUDAN + "2026"),
            plan("RREG26e", "ETH", None, 3.6e6, name="Regional Migrant Response Plan 2026"),
            plan("HSDN26", "SDN", 100e6, 40e6, kind=OWN)]

    def test_the_plans_without_an_amount_are_listed(self):
        recs, extra = build(self.ROWS, "2026-12-29")
        self.assertEqual([r["country"] for r in recs], ["SD"], "no plan item without a required amount")
        got = extra["without_amount"]
        self.assertEqual([(p["country"], p["appeal_code"]) for p in got],
                         [("EG", "RREG26d"), ("ET", "RREG26d"), ("ET", "RREG26e")])
        self.assertEqual(got[0]["funding_usd"], 49000000)
        self.assertEqual(extra["left_out"]["no_requirement"], 3)
        self.assertEqual(extra["requirements_usd"], 100000000)

    def test_they_stay_into_a_new_year_as_other_plans_do(self):
        self.assertEqual(len(build(self.ROWS, "2027-01-02")[1]["without_amount"]), 3)
        new = self.ROWS + [plan("RREG27d", "EGY", None, 0, 2027, name=SUDAN + "2027")]
        got = build(new, "2027-01-02")[1]["without_amount"]
        self.assertEqual([(p["country"], p["appeal_code"]) for p in got],
                         [("EG", "RREG27d"), ("ET", "RREG26d"), ("ET", "RREG26e")])
        self.assertEqual(build(self.ROWS, "2027-04-01")[1]["without_amount"], [])

    def test_the_licence_gate_covers_them(self):
        self.assertEqual(build(self.ROWS, "2026-12-29", {"s": "hdx-other"})[1]["without_amount"], [])

    def test_the_page_can_name_every_such_country(self):
        recs, extra = build(self.ROWS, "2026-12-29")
        gen = "2026-12-29T12:00:00Z"
        page = cli.page_data({"generated_at": gen, "method_version": feed.METHOD, "lanes": {}, "extra": {"hapi": extra}},
                             recs, feed.build_feed(recs, gen))
        self.assertEqual({page["country_names"].get(c) for c in ("EG", "ET")}, {"Egypt", "Ethiopia"})

    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_the_map_never_says_such_a_country_has_no_plan(self):
        js = (ROOT / "site_src" / "map.js").read_text(encoding="utf-8")
        data = {"names": {}, "notices": {}, "plans": {"SD": {"req": 100, "fund": 40, "n": 1}, "LB": {"req": 100, "fund": 40, "n": 1}},
                "unpriced": {"EG": [{"name": "Sudan plan", "fund": 49}], "LB": [{"name": "3RP", "fund": 5}]}}
        run = ("const window = {};\n" + js + "\nconst d = " + json.dumps(data) + "; d.usd = String; d.day = String;\n"
               "console.log(JSON.stringify(['EG', 'LB', 'SD', 'FR'].map(c => [window.ReliefMap.shade(c, d), "
               "window.ReliefMap.lines(c, d).map(l => l.join(' ')).join(' | ')])));")
        out = subprocess.run(["node", "-e", run], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        eg, lb, sd, fr = json.loads(out.stdout)
        self.assertEqual([eg[0], lb[0], sd[0], fr[0]], ["r", "3", "3", ""])
        self.assertNotIn("No UN-coordinated plan", eg[1])
        self.assertIn("Sudan plan", eg[1])
        self.assertIn("40% funded", lb[1])
        self.assertIn("3RP", lb[1])
        self.assertNotIn("Sudan plan", sd[1])
        self.assertIn("No UN-coordinated plan", fr[1])


class TotalOfThePlans(unittest.TestCase):
    """The total adds amounts stated for single countries. FTS states some of a regional plan for the region only."""
    def test_the_tile_says_what_it_leaves_out(self):
        app = (ROOT / "site_src" / "app.js").read_text(encoding="utf-8")
        i = app.index("each country's latest UN-coordinated plans")
        self.assertIn("for a whole region", app[i:i + 400])

    def test_a_plan_that_began_last_year_and_has_ended_is_counted_as_left_out(self):
        rows = [plan("OLKA2526", "LKA", 35.3e6, 35e6, kind="Other", start="2025-12-11", end="2026-04-30"),
                plan("HSDN26", "SDN", 100e6, 40e6, kind=OWN), plan("HSDN25", "SDN", 90e6, 40e6, 2025, kind=OWN)]
        recs, extra = build(rows, "2026-12-29")
        self.assertEqual([r["appeal_code"] for r in recs], ["HSDN26"])
        self.assertEqual(extra["left_out"]["ended"], 1)


class NationalAverages(unittest.TestCase):
    """WFP names some national averages as a market in a district, so the admin level alone does not find them."""
    def test_a_national_average_row_is_left_out(self):
        avg = [dict(r, market_name="Ankara (national average)", market_code="10253")
               for r in series([0.05, 0.06, 0.07], markets=("a",), cc="TUR")]
        recs, extra = foodprices.build(avg + series([0.01, 0.02, 0.03]), RES, LIC)
        self.assertEqual([r["country"] for r in recs], ["SD"])
        self.assertEqual(extra["national_average_only"], ["TR"])

    def test_a_country_with_markets_too_keeps_its_markets(self):
        avg = [dict(r, market_name="National Average", market_code="9") for r in series([9.0, 9.0, 9.0], markets=("a",))]
        [rec], extra = foodprices.build(avg + series([0.01, 0.02, 0.03]), RES, LIC)
        self.assertEqual((rec["food_prices"]["change"], rec["food_prices"]["markets"]), (0.02, 3))
        self.assertEqual(extra["national_average_only"], [])


def appeal(i, code, start, ev, cc="KE", status="Closed", **kw):
    return {"id": str(i), "code": code, "name": kw.pop("name", "Kenya - Floods"), "status_display": status,
            "atype_display": "DREF", "start_date": f"{start}T00:00:00Z", "end_date": "2026-12-31T00:00:00Z",
            "event": ev, "country": {"iso": cc, "id": 1, "name": "Kenya"}, "amount_requested": 1, "amount_funded": 1, **kw}


class EmergenciesFromBeforeTheWindow(unittest.TestCase):
    """An emergency counts once, at its first appeal, also when that appeal is older than the ten-year baseline."""
    NOW = [appeal(1, "MDRKE042", "2018-03-23", 340), appeal(2, "MDRKE050", "2020-01-01", 500)]
    OLD = [appeal(3, "MDRKE018", "2011-10-06", 340)]

    def test_a_later_appeal_does_not_make_it_new(self):
        day = date(2026, 12, 28)
        active = [appeal(9, "MDRKE080", "2026-12-01", 900, status="Active")]
        [rec], extra = ifrc.build(active, self.NOW, day, self.OLD)
        pc = rec["place_context"]
        self.assertEqual((pc["emergencies_in_baseline"], pc["appeals_in_baseline"]), (1, 2))
        self.assertEqual((extra["baseline_appeals"], extra["earlier_appeals"]), (3, 1))

    def test_the_collector_reads_the_earlier_appeals(self):
        seen = []

        def get(url, timeout):
            seen.append(url)
            rows = ([appeal(100 + i, f"MDRKE{100 + i}", "2026-12-01", 900 + i, status="Active") for i in range(60)]
                    if "status=0" in url else self.OLD if "start_date__lt=2016-12-28" in url else self.NOW)
            return json.dumps({"count": len(rows), "next": None, "results": rows}).encode()

        out, _ = cli._lane_ifrc(None, "2026-12-28T12:00:00Z", get, {})  # noqa: SLF001
        self.assertEqual(out["records"][0]["place_context"]["emergencies_in_baseline"], 1)
        self.assertFalse(any(r["code"] == "MDRKE018" for r in out["archive"]), "older appeals are used for the count only")
        self.assertEqual(len(seen), 3)


class ARegionalAppealWithNoCountry(unittest.TestCase):
    """MDRS10005 is active and filed under GO's "Africa Region", which has no country code."""
    A = appeal(3998, "MDRS10005", "2024-12-17", None, cc=None, status="Active", name="Malawi - Cyclone Chido",
               atype_display="Emergency Appeal", amount_requested=0.0, amount_funded=500000.0,
               sector="Country cluster for Zimbabwe, Malawi and Zambia", region={"id": 0, "region_name": "Africa"})
    A["country"] = {"iso": None, "id": 285, "record_type": 3, "name": "Africa Region"}
    A["end_date"] = "2025-12-31T00:00:00Z"

    def test_it_is_published_with_no_country_of_its_own(self):
        [rec], extra = ifrc.build([self.A], [], date(2026, 12, 29))
        ifrc.add_countries([rec], None)
        self.assertEqual((extra["active"], extra["no_country"], extra["regional"]), (1, 0, 1))
        self.assertEqual((rec["country"], rec["countries"], rec["past_end_date"]), (None, [], True))
        self.assertEqual(rec["url"], "https://go.ifrc.org/regions/0")
        gen = "2026-12-29T12:00:00Z"
        self.assertNotIn("multi-country", feed.summary(rec, gen))
        self.assertIn("GO records it under Africa Region (Country cluster", feed.summary(rec, gen))
        self.assertEqual(feed.feature(rec, gen)["properties"]["countries"], [])
        page = cli.page_data({"generated_at": gen, "method_version": feed.METHOD, "lanes": {}, "extra": {}}, [rec],
                             feed.build_feed([], gen))
        self.assertEqual([r["in_feed"] for r in page["items"]], [False])

    def test_an_appeal_with_no_country_and_no_regional_code_is_still_left_out(self):
        self.assertIsNone(ifrc.record(dict(self.A, code=None)))


if __name__ == "__main__":
    unittest.main()
