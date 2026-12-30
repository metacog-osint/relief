"""The WFP food-price lane (relief/foodprices.py) and RL-IND-5. Offline, standard library.

    python -m unittest discover -s tests
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "doctrine" / "kit" / "python"))
sys.path.insert(0, str(ROOT / "tests"))

from relief import feed, foodprices  # noqa: E402
from test_relief import KEYS, NOW, getter  # noqa: E402
from tic_doctrine import contract, registers  # noqa: E402

_spec = importlib.util.spec_from_file_location("relief_cli_fp", ROOT / "tools" / "relief.py")
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)
FIX = ROOT / "tests" / "fixtures"
RES = [{"resource_hdx_id": "r1", "dataset_hdx_stub": "global-wfp-food-prices", "dataset_hdx_title": "Global - Food Prices",
        "dataset_hdx_provider_name": "WFP - World Food Programme", "update_date": "2026-12-13T10:10:07"}]
LIC = {"global-wfp-food-prices": "cc-by-igo"}


def row(market, commodity, month, price, cc="SDN", **kw):
    return {"location_code": cc, "admin_level": 2, "resource_hdx_id": "r1", "market_code": market,
            "commodity_code": commodity, "commodity_name": f"food {commodity}", "unit": "KG", "currency_code": "SDG",
            "price_flag": "actual", "price_type": "Retail", "price": price,
            "reference_period_start": f"{month}-15T00:00:00", "reference_period_end": f"{month}-28T23:59:59", **kw}


def series(rises, months=("2026-10", "2026-11"), markets=("m1", "m2", "m3"), cc="SDN"):
    """Three markets for each commodity, priced 100 in the first month and 100 * (1 + rise) in the second."""
    out = []
    for i, rise in enumerate(rises):
        for mk in markets:
            out += [row(mk, str(i), months[0], 100.0, cc), row(mk, str(i), months[1], 100.0 * (1 + rise), cc)]
    return out


class Measure(unittest.TestCase):
    def test_median_of_series_changes(self):
        recs, _ = foodprices.build(series([0.05, 0.12, 0.30]), RES, LIC)
        fp = recs[0]["food_prices"]
        self.assertEqual((fp["month"], fp["prior_month"], fp["change"], fp["series"]), ("2026-11", "2026-10", 0.12, 3))
        self.assertEqual((fp["series_rising"], fp["series_falling"]), (3, 0))
        self.assertEqual([s["change"] for s in fp["largest_rises"]], [0.3, 0.12, 0.05])
        self.assertEqual(recs[0]["key"], "fp:SD")
        self.assertTrue(feed.item_id(recs[0]["key"]).startswith("RL-FP-"))

    def test_only_markets_priced_in_both_months(self):
        # A dear market that appears only in November must not move the national price.
        rows = series([0.0, 0.0, 0.0]) + [row("m9", "0", "2026-11", 900.0)]
        recs, _ = foodprices.build(rows, RES, LIC)
        self.assertEqual(recs[0]["food_prices"]["change"], 0.0)

    def test_needs_three_series_and_consecutive_months(self):
        self.assertEqual(foodprices.build(series([0.3, 0.3]), RES, LIC)[0], [])
        self.assertEqual(foodprices.build(series([0.3] * 3, months=("2026-09", "2026-11")), RES, LIC)[0], [])

    def test_each_country_takes_its_own_latest_pair(self):
        rows = series([0.3] * 3, months=("2026-08", "2026-09"))
        # Sudan: October prices for only two of its foods, too few for an October figure; no November at all.
        rows += [row(mk, c, "2026-10", 120.0) for mk in ("m1", "m2", "m3") for c in ("0", "1")]
        recs, _ = foodprices.build(rows + series([0.02] * 3, cc="TUR"), RES, LIC)
        got = {r["country"]: (r["food_prices"]["month"], r["food_prices"]["change"]) for r in recs}
        self.assertEqual(got["SD"], ("2026-09", 0.3))
        self.assertEqual(got["TR"], ("2026-11", 0.02))

    def test_january_follows_december(self):
        recs, _ = foodprices.build(series([0.0] * 3, months=("2026-12", "2027-01")), RES, LIC)
        self.assertEqual(recs[0]["food_prices"]["prior_month"], "2026-12")

    def test_national_average_and_other_rows_left_out(self):
        rows = series([0.0] * 3)
        rows += [row("avg", "0", "2026-11", 500.0, admin_level=0), row("m1", "0", "2026-11", 500.0, price_flag="forecast"),
                 row("m1", "0", "2026-11", 500.0, price_type="Wholesale"), row("m1", "0", "2026-11", None)]
        self.assertEqual(foodprices.build(rows, RES, LIC)[0][0]["food_prices"]["change"], 0.0)

    def test_closed_licence_publishes_nothing(self):
        recs, extra = foodprices.build(series([0.3] * 3), RES, {"global-wfp-food-prices": "hdx-other"})
        self.assertEqual((recs, extra["left_out"]["licence"]), ([], 1))
        self.assertEqual(foodprices.build(series([0.3] * 3), RES, {})[0], [])

    def test_start_day(self):
        self.assertEqual(foodprices.start_day(date(2026, 12, 23)), "2026-08-01")
        self.assertEqual(foodprices.start_day(date(2027, 2, 1)), "2026-10-01")


class Hold(unittest.TestCase):
    """A jump that means a new unit or currency in the file is held back, for any country and in both directions."""

    def one(self, rises, cc="SDN"):
        recs, extra = foodprices.build(series(rises, cc=cc), RES, LIC)
        return recs[0], extra

    def test_a_tenfold_jump_is_held_back_for_any_country(self):
        for cc, a2 in (("MRT", "MR"), ("SDN", "SD"), ("SYR", "SY")):
            r, extra = self.one([8.3] + [9.0] * 11 + [11.0, 0.1], cc)
            fp = r["food_prices"]
            self.assertEqual((r["country"], fp["change"], fp["largest_rises"], fp["series"]), (a2, None, [], 14))
            self.assertEqual(fp["held"], {"median_ratio": 10.0, "limit_ratio": 5.0})
            self.assertEqual(extra["held_back"], [a2])
            self.assertIsNone(feed.rule("foodprices", r, NOW))
            self.assertIn("change held back for November 2026", feed.fp_title(r))
            self.assertIn("costs 10 times what it did", feed.fp_summary(r))
            self.assertNotIn("%", feed.fp_title(r) + feed.fp_summary(r))

    def test_the_correction_back_down_is_held_too(self):
        r, _ = self.one([-0.9] * 5)
        self.assertEqual(r["food_prices"]["held"]["median_ratio"], 0.1)
        self.assertIn("costs 10% of what it did", feed.fp_summary(r))

    def test_limits(self):
        for rise, held in ((3.99, False), (4.0, True), (-0.79, False), (-0.81, True), (0.3, False)):
            self.assertEqual("held" in self.one([rise] * 3)[0]["food_prices"], held, rise)

    def test_one_food_that_jumps_does_not_hold_the_country_or_leave_the_list(self):
        r, extra = self.one([9.0, 0.12, 0.05, 0.12, 0.01])
        self.assertEqual((r["food_prices"]["change"], extra["held_back"]), (0.12, []))
        self.assertEqual(r["food_prices"]["largest_rises"][0]["change"], 9.0)

    def test_holding_twice_changes_nothing(self):
        fp = self.one([9.0] * 3)[0]["food_prices"]
        self.assertEqual(foodprices.hold(fp), fp)


class Rule(unittest.TestCase):
    def test_hdx_signals_levels(self):
        for ch, level in ((0.0999, None), (0.10, "high"), (0.25, "high"), (0.2501, "severe"), (-0.5, None)):
            self.assertEqual(feed.ind5({"change": ch}), level, ch)
        self.assertIsNone(feed.ind5(None))
        r = {"country": "SD", "food_prices": {"change": 0.3, "prior_month": "2026-10"}}
        hit = feed.rule("foodprices", r, NOW)
        self.assertEqual((hit["indicator"], hit["level"]), ("RL-IND-5", "severe"))
        self.assertIsNone(feed.rule("foodprices", {**r, "food_prices": {"change": 0.05, "prior_month": "2026-10"}}, NOW))


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for part in ("doctrine", "site_src"):
            shutil.copytree(ROOT / part, self.tmp / part)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_items_pass_contract_and_check(self):
        snap = cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS)
        self.assertEqual(snap["lanes"]["foodprices"]["status"], "ok")
        self.assertEqual(snap["extra"]["foodprices"]["licences"]["global-wfp-food-prices"]["read"], "live")
        cli.build_site(self.tmp)
        self.assertEqual(cli.check_all(self.tmp), [])
        doc = json.loads((self.tmp / "site" / "data" / "feed.geojson").read_text(encoding="utf-8"))
        regs = registers.ids(self.tmp / "doctrine")
        fps = [f for f in doc["features"] if f["properties"]["id"].startswith("RL-FP-")]
        self.assertEqual(len(fps), len(snap["records"]["foodprices"]))
        for f in fps:
            p = f["properties"]
            self.assertEqual([m for _, sev, m in contract.check(f, regs) if sev == "error"], [], p["id"])
            self.assertEqual(p["tier"] == "anomaly", p["food_prices"]["level"] is not None, p["id"])
            self.assertNotIn("corroboration", p)
            self.assertIn("local currency", p["summary"])
        # The recorded rows give Sudan a November rise over 25%: level severe.
        sd = next(f["properties"] for f in fps if f["properties"]["countries"] == ["SD"])
        self.assertEqual((sd["tier"], sd["food_prices"]["level"], sd["signal"]["name"]),
                         ("anomaly", "severe", "food_price_change_month_on_month"))
        self.assertTrue((self.tmp / "site" / "feeds" / "lane" / "fp.xml").exists())

    def test_check_fails_a_wrong_level(self):
        snap = cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS)
        cli.build_site(self.tmp)
        path = self.tmp / "site" / "data" / "feed.geojson"
        doc = json.loads(path.read_text(encoding="utf-8"))
        f = next(f for f in doc["features"] if f["properties"]["id"].startswith("RL-FP-")
                 and f["properties"]["tier"] == "routine")
        f["properties"]["food_prices"]["level"] = "high"
        path.write_text(json.dumps(doc), encoding="utf-8")
        self.assertTrue(any("RL-IND-5" in e for e in cli.check_all(self.tmp)))
        self.assertTrue(snap["records"]["foodprices"])

    def test_a_last_good_copy_from_before_the_rule_is_held_back_at_build(self):
        snap = cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS)
        r = next(r for r in snap["records"]["foodprices"] if r["country"] == "SD")
        r["food_prices"].update(change=9.0)
        cli.build_site(self.tmp, snap)
        self.assertEqual(cli.check_all(self.tmp), [])
        path = self.tmp / "site" / "data" / "feed.geojson"
        doc = json.loads(path.read_text(encoding="utf-8"))
        p = next(f["properties"] for f in doc["features"] if f["properties"]["id"] == feed.item_id("fp:SD"))
        self.assertEqual((p["tier"], p["food_prices"]["level"], p["food_prices"]["change"]), ("routine", None, None))
        page = json.loads((self.tmp / "site" / "data" / "snapshot.json").read_text(encoding="utf-8"))
        self.assertNotIn(p["id"], [m["id"] for m in page["marked"]])
        # check fails a jump that was published after all
        p["food_prices"] = {**p["food_prices"], "change": 9.0, "held": None, "level": "severe"}
        path.write_text(json.dumps(doc), encoding="utf-8")
        self.assertTrue(any("must be held back" in e for e in cli.check_all(self.tmp)))

    def test_licence_falls_back_to_recorded(self):
        def down(url, timeout):
            if "data.humdata.org" in url:
                raise OSError("bot check")
            return getter(url, timeout)
        snap = cli.collect(self.tmp, getter=down, now=NOW, keys=KEYS)
        self.assertEqual(snap["lanes"]["foodprices"]["status"], "ok")
        self.assertTrue(snap["extra"]["foodprices"]["licences"]["global-wfp-food-prices"]["read"].startswith("recorded"))

    def test_no_market_price_rows_published(self):
        cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS)
        cli.build_site(self.tmp)
        for p in (self.tmp / "site" / "data").glob("*.json*"):
            txt = p.read_text(encoding="utf-8")
            self.assertNotIn('"market_code"', txt, p.name)
            self.assertNotIn('"market_name"', txt, p.name)


if __name__ == "__main__":
    unittest.main()
