"""Offline tests on cut-down recorded replies (tests/make_fixtures.py). Standard library only.

    python -m unittest discover -s tests
"""
from __future__ import annotations

import json
import re
import shutil
import sys
import tempfile
import unittest
import urllib.parse
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "doctrine" / "kit" / "python"))

import importlib.util  # noqa: E402

from relief import archive, feed, hapi, ifrc, iso, places, reliefweb, who_don  # noqa: E402

# The CLI (tools/relief.py) shares its name with the package, so it is loaded by path, not by import.
_spec = importlib.util.spec_from_file_location("relief_cli", ROOT / "tools" / "relief.py")
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)
from tic_doctrine import contract, ladder, registers  # noqa: E402

FIX =ROOT / "tests" / "fixtures"
NOW = "2026-11-16T02:00:00Z"
KEYS = {"HDX_HAPI_APP_IDENTIFIER": "test-hapi-identifier", "RELIEFWEB_APPNAME": "test-relief-appname"}
SEEN: list[str] = []


def getter(url: str, timeout: int) -> bytes:
    SEEN.append(url)
    for k in KEYS.values():
        assert k not in url, "a key reached a URL the getter (and the raw index) sees"
    if "hapi.humdata.org" in url:
        if "offset=0" not in url:
            return json.dumps({"data": []}).encode()
        name = ("hapi_foodprices.json" if "food-prices-market-monitor" in url else
                "hapi_foodprices_resources.json" if "resource_hdx_id=" in url else
                "hapi_funding.json" if "coordination-context/funding" in url else
                "hapi_needs.json" if "humanitarian-needs" in url else "hapi_resources.json")
        return (FIX / name).read_bytes()
    if "data.humdata.org/dataset/" in url and url.endswith(".xlsx"):
        month = re.search(r"/(\d{6})[-_ ]", url).group(1)
        return (FIX / f"inform_severity_{month}.xlsx").read_bytes()
    if "data.humdata.org/api/3/action/package_show" in url:
        stub = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["id"][0]
        return (FIX / f"hdx_package_{stub}.json").read_bytes()
    if "api.reliefweb.int" in url:
        if "/disasters?" in url:
            return (FIX / "rw_disasters.json").read_bytes()
        frm = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["filter[value][from]"][0]
        return (FIX / ("rw_week.json" if frm == reliefweb.windows(NOW)["week"][0] else "rw_baseline.json")).read_bytes()
    if "goadmin.ifrc.org/api/v2/event/" in url:
        ev = url.split("/api/v2/event/")[1].split("/")[0]
        return json.dumps(json.loads((FIX / "ifrc_events.json").read_text(encoding="utf-8"))[ev]).encode()
    if "goadmin.ifrc.org" in url and "start_date__lt" in url:
        return json.dumps({"count": 0, "next": None, "results": []}).encode()
    if "goadmin.ifrc.org" in url:
        return (FIX / ("ifrc_active.json" if "status=0" in url else "ifrc_history.json")).read_bytes()
    if "ecdc.europa.eu/en/public-health-events" in url:
        if "page=0" in url:
            return (FIX / "ecdc_p0.html").read_bytes()
        return b"<html><main>/en/public-health-events 0 results</main></html>"
    if "who.int/api" in url:
        if "skip=0" in url:
            return (FIX / "who_p0.json").read_bytes()
        return json.dumps({"value": []}).encode()
    raise AssertionError(f"unexpected URL {url}")


def failing(url: str, timeout: int) -> bytes:
    raise OSError("network down")


def catalogue_down(url: str, timeout: int) -> bytes:
    if "data.humdata.org" in url:
        raise OSError("bot check")
    return getter(url, timeout)


def leaky(url: str, timeout: int) -> bytes:
    if "api.reliefweb.int" in url:
        raise OSError(f"refused for {KEYS['RELIEFWEB_APPNAME']}")
    return getter(url, timeout)


class Places(unittest.TestCase):
    CASES = [
        ("Middle East respiratory syndrome (MERS) – Qatar", "Middle East respiratory syndrome (MERS)", ["QA"], []),
        ("Ebola disease caused by Bundibugyo virus, Democratic Republic of the Congo, Kenya and Nigeria",
         "Ebola disease caused by Bundibugyo virus", ["CD", "KE", "NG"], []),
        ("Sudan virus disease – Uganda", "Sudan virus disease", ["UG"], []),
        ("Marburg Virus Disease–United Republic of Tanzania", "Marburg Virus Disease", ["TZ"], []),
        ("Human infection caused by avian Influenza A(H5N2)-Mexico", "Human infection caused by avian Influenza A(H5N2)",
         ["MX"], []),
        ("COVID-19 - Global Situation", "COVID-19", [], ["Global"]),
        ("Chapare haemorrhagic fever- the Plurinational State of Bolivia", "Chapare haemorrhagic fever", ["BO"], []),
        ("Dengue – Iran (Islamic Republic of)", "Dengue", ["IR"], []),
        ("Chikungunya - La Réunion and Mayotte", "Chikungunya", ["RE", "YT"], []),
        ("Marburg virus disease - The Republic of Rwanda", "Marburg virus disease", ["RW"], []),
        ("Yellow fever - WHO African Region", "Yellow fever", [], ["WHO African Region"]),
        ("Rift Valley fever- Mauritania and Senegal", "Rift Valley fever", ["MR", "SN"], []),
        ("Yellow fever- East, West and Central Africa region", "Yellow fever", [], ["East, West and Central Africa"]),
        ("Nipah virus infection-India", "Nipah virus infection", ["IN"], []),
        ("Mpox clade Ia-Germany", "Mpox clade Ia", ["DE"], []),
        ("Crimean-Congo haemorrhagic fever", "Crimean-Congo haemorrhagic fever", [], []),
    ]

    def test_real_titles(self):
        for title, disease, ccs, regions in self.CASES:
            d, place = places.split_title(title)
            got, rg, _ = places.countries_in(place or "")
            self.assertEqual(d, disease, title)
            self.assertEqual(got, ccs, title)
            self.assertEqual(rg, regions, title)

    def test_no_place(self):
        self.assertEqual(places.split_title("Avian Influenza A(H9N2)"), ("Avian Influenza A(H9N2)", None))

    def test_longest_name_wins(self):
        self.assertEqual(places.countries_in("Niger and Nigeria")[0], ["NE", "NG"])
        self.assertEqual(places.countries_in("South Sudan")[0], ["SS"])
        self.assertEqual(places.countries_in("Guinea-Bissau")[0], ["GW"])

    def test_territory_point(self):
        self.assertIsNotNone(places.point("RE"))


class Baseline(unittest.TestCase):
    def test_poisson_tail(self):
        self.assertEqual(ifrc.poisson_tail(0, 1.0), 1.0)
        self.assertAlmostEqual(ifrc.poisson_tail(1, 1.0), 1 - 0.36787944, places=6)
        self.assertLess(ifrc.poisson_tail(5, 0.3), 0.001)

    def test_recent_not_in_baseline(self):
        today = date(2026, 11, 16)
        hist = [{"country": "XX", "start_date": "2026-11-01"}, {"country": "XX", "start_date": "2026-10-01"},
                {"country": "XX", "start_date": "2020-01-01"}]
        ctx = ifrc.place_context(hist, today)["XX"]
        self.assertEqual(ctx["appeals_last_90_days"], 2)
        self.assertEqual(ctx["appeals_in_baseline"], 1)
        self.assertEqual((ctx["emergencies_last_90_days"], ctx["emergencies_in_baseline"]), (2, 1))

    @staticmethod
    def kenya(today: date, second_flood_emergency: str) -> list[dict]:
        """Kenya's record on 9 Dec 2026 in outline: 29 emergencies in the ten-year baseline and four appeals in the
        last 90 days, two of them for the floods (an "imminent" allocation, then an Early Action Protocol)."""
        old = [{"country": "KE", "appeal_id": str(i), "emergency_id": str(1000 + i),
                "start_date": date(2017 + i % 9, 1 + i % 12, 15).isoformat()} for i in range(29)]
        new = [("73", "8072", "2026-09-14", False), ("74", "8177", "2026-10-27", True),
               ("75", "8129", "2026-10-29", False), ("76", second_flood_emergency, "2026-12-01", True)]
        return old + [{"country": "KE", "appeal_id": a, "emergency_id": e, "start_date": d, "anticipatory": ant}
                      for a, e, d, ant in new]

    def test_one_emergency_with_two_appeals_counts_once(self):
        today = date(2026, 12, 9)
        gen = "2026-12-09T12:00:00Z"
        ctx = ifrc.place_context(self.kenya(today, "8177"), today)["KE"]
        self.assertEqual((ctx["appeals_last_90_days"], ctx["emergencies_last_90_days"]), (4, 3))
        self.assertEqual((ctx["emergencies_in_baseline"], ctx["mean_per_90_days"]), (29, 0.733))
        self.assertEqual(ctx["tail_probability"], round(ifrc.poisson_tail(3, 29 / (3562 / 90)), 4))
        self.assertGreater(ctx["tail_probability"], feed.IND1_P)
        self.assertEqual(ctx["anticipatory_last_90_days"], 1, "the flood emergency has only anticipatory allocations")
        for r in self.kenya(today, "8177")[-4:]:
            self.assertIsNone(feed.rule("ifrc", {**r, "place_context": ctx}, gen), r["appeal_id"])
        text = feed.place_text("Kenya", ctx)
        self.assertIn("Kenya has had 3 emergencies draw a first IFRC appeal in the last 90 days (4 appeals in all; "
                      "1 of them with only anticipatory allocations so far), against an average of 0.73", text)
        # four separate emergencies would be unusual, as four appeals were before
        four = ifrc.place_context(self.kenya(today, "8200"), today)["KE"]
        self.assertEqual((four["emergencies_last_90_days"], four["anticipatory_last_90_days"]), (4, 2))
        self.assertLess(four["tail_probability"], feed.IND1_P)
        hit = feed.rule("ifrc", {**self.kenya(today, "8200")[-1], "place_context": four}, gen)
        self.assertEqual(hit["indicator"], "RL-IND-1")
        sig = feed.signal("ifrc", {"place_context": four}, hit)
        self.assertEqual((sig["name"], sig["value"], sig["unit"]), ("ifrc_emergencies_first_appeal_90d", 4, "emergencies"))

    def test_an_emergency_is_counted_at_its_first_appeal(self):
        today = date(2026, 12, 9)
        hist = [
            # a DREF in the baseline and its Emergency Appeal in the window: a baseline emergency, not a new one
            {"country": "XX", "appeal_id": "1", "emergency_id": "50", "start_date": "2026-06-01"},
            {"country": "XX", "appeal_id": "2", "emergency_id": "50", "start_date": "2026-11-01"},
            # two baseline appeals for one emergency: one baseline emergency
            {"country": "XX", "appeal_id": "3", "emergency_id": "51", "start_date": "2020-01-01"},
            {"country": "XX", "appeal_id": "4", "emergency_id": "51", "start_date": "2020-03-01"},
            # no emergency record: each appeal is its own
            {"country": "XX", "appeal_id": "5", "emergency_id": None, "start_date": "2026-11-05"},
            {"country": "XX", "appeal_id": "6", "emergency_id": None, "start_date": "2026-11-06", "anticipatory": True},
            # the same emergency in another country is that country's own
            {"country": "YY", "appeal_id": "7", "emergency_id": "50", "start_date": "2026-11-02"},
            # an emergency whose first appeal is older than the ten-year read is in neither count
            {"country": "XX", "appeal_id": "8", "emergency_id": "52", "start_date": "2015-01-01"},
            {"country": "XX", "appeal_id": "9", "emergency_id": "52", "start_date": "2026-11-07"},
        ]
        ctx = ifrc.place_context(hist, today)
        xx = ctx["XX"]
        self.assertEqual((xx["emergencies_last_90_days"], xx["emergencies_in_baseline"]), (2, 2))
        self.assertEqual((xx["appeals_last_90_days"], xx["appeals_in_baseline"]), (4, 3))
        self.assertEqual(xx["anticipatory_last_90_days"], 1)
        self.assertEqual((ctx["YY"]["emergencies_last_90_days"], ctx["YY"]["emergencies_in_baseline"]), (1, 0))
        # an emergency is anticipatory only while every appeal for it is
        mixed = [{"country": "ZZ", "appeal_id": "1", "emergency_id": "9", "start_date": "2026-11-01", "anticipatory": True},
                 {"country": "ZZ", "appeal_id": "2", "emergency_id": "9", "start_date": "2026-11-20"}]
        self.assertEqual(ifrc.place_context(mixed, today)["ZZ"]["anticipatory_last_90_days"], 0)

    def test_anticipatory_allocations_are_read_from_type_and_name(self):
        yes = ["Kenya-Floods-imminent DREF", "Kenya Floods EAP", "Madagascar - Floods sEAP", "Ethiopia - Drought EAP",
               "Niger - Imminent Floods", "Venezuela - Anticipatory Actions for Floods", "Burundi BVD preparedness",
               "South Sudan - Ebola Virus Disease Readiness", "Nepal: Early Action Protocol for floods",
               "Bangladesh - Cyclone forecast-based action"]
        no = ["Kenya - Population Movement", "Kenya - Polio outbreak", "Bolivia - Drought", "Philippines - Typhoon Leap",
              "Seaport explosion", ""]
        for name in yes:
            self.assertTrue(ifrc.is_anticipatory({"name": name}), name)
        for name in no:
            self.assertFalse(ifrc.is_anticipatory({"name": name}), name)
        self.assertTrue(ifrc.is_anticipatory({"name": "Kenya - Floods", "atype_display": "Forecast Based Action"}))
        a = {"id": "1", "code": "MDRKE076", "name": "Kenya Floods EAP", "country": {"iso": "KE", "id": 93},
             "start_date": "2026-12-01T00:00:00Z", "status_display": "Active", "atype_display": "DREF"}
        self.assertIs(ifrc.record(a)["anticipatory"], True)
        self.assertNotIn("anticipatory", ifrc.record(dict(a, name="Kenya - Polio outbreak")))
        # Relief's own reading of the name is not part of the stored record, so no appeal's archive hash moves
        self.assertEqual(archive.digest(archive.content(ifrc.record(a))),
                         archive.digest(archive.content({k: v for k, v in ifrc.record(a).items() if k != "anticipatory"})))
        item = feed.feature({**ifrc.record(a), "past_end_date": False, "place_context": None, "end_date": "2027-06-30"},
                            "2026-12-09T12:00:00Z")["properties"]
        self.assertIs(item["appeal"]["anticipatory"], True)
        self.assertIn("anticipatory allocation, made ahead of a forecast or expected hazard", item["summary"])


class Iso(unittest.TestCase):
    def test_codes(self):
        self.assertEqual(iso.a2("hti"), "HT")
        self.assertEqual(iso.a2("XKX"), "XK")
        self.assertIsNone(iso.a2("wld"))
        self.assertEqual(len(set(iso.ALPHA3.values())), len(iso.ALPHA3))


class HapiNeeds(unittest.TestCase):
    def test_total_preferred(self):
        rows = [{"location_code": "MMR", "reference_period_start": "2025-01-01T00:00:00", "sector_code": "Intersectoral",
                 "admin_level": 0, "category": c, "population_status": "INN", "population": n, "resource_hdx_id": "r"}
                for c, n in (("", 1957173), ("total", 19902649))]
        self.assertEqual(hapi.needs_by_country(rows)[("MM", 2025)]["people_in_need"], 19902649)

    def test_licence_gate(self):
        fund = json.loads((FIX / "hapi_funding.json").read_text(encoding="utf-8"))["data"]
        res = json.loads((FIX / "hapi_resources.json").read_text(encoding="utf-8"))["data"]
        recs, extra = hapi.build(fund, [], res, {}, date(2026, 11, 16))   # no licence read: nothing published
        self.assertEqual(recs, [])
        self.assertGreater(extra["left_out"]["licence"], 0)
        recs, _ = hapi.build(fund, [], res, {r["dataset_hdx_stub"]: "cc-by-igo" for r in res}, date(2026, 11, 16))
        self.assertTrue(recs)
        self.assertTrue(all(r["appeal_code"] != hapi.NOT_SPECIFIED for r in recs))

    # Plans across a new year: they end on 31 December and the next year's are listed one at a time.
    META = [{"resource_hdx_id": "r", "dataset_hdx_stub": "s"}]

    def plans(self, rows, day, needs=()):
        fund = [{"resource_hdx_id": "r", "appeal_code": code, "appeal_name": code, "appeal_type": kind,
                 "requirements_usd": 100.0, "funding_usd": 25.0, "location_code": iso3,
                 "reference_period_start": f"{start}T00:00:00", "reference_period_end": f"{end}T23:59:59"}
                for code, kind, iso3, start, end in rows]
        recs, extra = hapi.build(fund, list(needs), self.META, {"s": "cc-by"}, date.fromisoformat(day))
        return {r["appeal_code"]: r for r in recs}, extra

    OWN, REGIONAL = "Humanitarian needs and response plan", "Regional response plan"
    OLD = [("HKEN25", OWN, "KEN", "2025-01-01", "2025-12-31"), ("HKEN26", OWN, "KEN", "2026-01-01", "2026-12-31"),
           ("HMOZ26", OWN, "MOZ", "2026-01-01", "2026-12-31"), ("FMOZ26", "Flash appeal", "MOZ", "2026-01-01", "2026-05-31"),
           ("RKEN26", REGIONAL, "KEN", "2026-01-01", "2026-12-31")]

    def test_plans_stay_when_the_new_year_has_none(self):
        before, _ = self.plans(self.OLD, "2026-12-31")
        self.assertEqual(set(before), {"HKEN26", "HMOZ26", "FMOZ26", "RKEN26"})
        self.assertFalse(any("carried" in r for r in before.values()))
        for day in ("2027-01-01", "2027-01-11", "2027-03-31"):
            recs, extra = self.plans(self.OLD, day)
            self.assertEqual(set(recs), {"HKEN26", "HMOZ26", "RKEN26"}, day)   # the appeal that ended in May has gone
            self.assertTrue(all(r["carried"] and r["year"] == 2026 for r in recs.values()))
            self.assertEqual(recs["HKEN26"]["prior_year_plan"]["appeal_code"], "HKEN25")
            self.assertEqual((extra["published"], extra["carried"]), (3, 3))
        self.assertEqual(self.plans(self.OLD, "2027-04-01")[0], {})

    def test_a_new_plan_replaces_only_its_own_kind(self):
        new = self.OLD + [("HKEN27", "Humanitarian response plan", "KEN", "2027-01-01", "2027-12-31")]
        recs, extra = self.plans(new, "2027-01-04")
        self.assertEqual(set(recs), {"HKEN27", "HMOZ26", "RKEN26"})
        self.assertNotIn("carried", recs["HKEN27"])
        self.assertEqual(extra["carried"], 2)

    def test_a_response_plan_follows_a_flash_appeal_and_not_the_reverse(self):
        rows = [("FPSE26", "Flash appeal", "PSE", "2026-01-01", "2026-12-31"), ("HHTI26", self.OWN, "HTI", "2026-01-01", "2026-12-31"),
                ("HPSE27", self.OWN, "PSE", "2027-01-01", "2027-12-31"), ("FHTI27", "Flash appeal", "HTI", "2027-01-01", "2027-06-30")]
        self.assertEqual(set(self.plans(rows, "2027-01-11")[0]), {"HPSE27", "HHTI26", "FHTI27"})

    def test_a_regional_plan_follows_only_its_namesake(self):
        def row(code, name):
            return {"_cc": "UG", "appeal_code": code, "appeal_name": name, "appeal_type": self.REGIONAL}
        uganda, sudan = row("RUGA26", "Uganda Regional Refugee Response Plan 2026"), "Sudan Emergency: Regional Refugee Response Plan "
        self.assertFalse(hapi.follows(row("RREG27", sudan + "2027"), uganda))
        self.assertTrue(hapi.follows(row("RREG27a", "Uganda Regional Refugee Response Plan 2027"), uganda))
        self.assertTrue(hapi.follows(row("RREG27d", sudan + "2027"), row("RRSDN26", sudan + "2026")))
        self.assertFalse(hapi.follows(row("RREG27", "Venezuela plan 2027"), row("RREG26d", sudan + "2026")))
        self.assertTrue(hapi.follows(row("RUGA27", "Uganda plan"), uganda))

    def test_a_listed_successor_without_an_amount_is_said(self):
        fund = [{"resource_hdx_id": "r", "appeal_code": c, "appeal_name": c, "appeal_type": self.OWN, "location_code": "AFG",
                 "requirements_usd": usd, "funding_usd": 0, "reference_period_start": f"{y}-01-01", "reference_period_end": f"{y}-12-31"}
                for c, usd, y in (("HAFG26", 100.0, 2026), ("HAFG27", None, 2027))]
        [rec], _ = hapi.build(fund, [], self.META, {"s": "cc-by"}, date(2027, 1, 4))
        self.assertEqual((rec["appeal_code"], rec["successor_listed"]), ("HAFG26", True))
        self.assertIn("FTS lists its 2027 successor without a required amount", feed.hapi_summary(rec))

    def test_a_kept_plan_keeps_its_needs_and_its_own_year(self):
        needs = [{"sector_code": "Intersectoral", "admin_level": 0, "category": "total", "population_status": "INN",
                  "location_code": "KEN", "reference_period_start": f"{y}-01-01", "population": n, "resource_hdx_id": "r"}
                 for y, n in ((2025, 100), (2026, 130))]
        now = self.plans(self.OLD, "2026-12-31", needs)[0]["HKEN26"]
        kept = self.plans(self.OLD, "2027-01-02", needs)[0]["HKEN26"]
        self.assertEqual(kept["needs"], now["needs"])
        self.assertEqual(feed.rule("hapi", kept, "2027-01-02T00:00:00Z"), feed.rule("hapi", now, "2026-12-31T00:00:00Z"))
        text = feed.hapi_summary(kept)
        self.assertIn("This is the 2026 plan", text)
        self.assertNotIn("last year", text.lower())

    def test_a_new_plan_without_a_needs_figure_shows_the_year_before(self):
        needs = [{"sector_code": "Intersectoral", "admin_level": 0, "category": "total", "population_status": "INN",
                  "location_code": "KEN", "reference_period_start": f"{y}-01-01", "population": n, "resource_hdx_id": "r"}
                 for y, n in ((2025, 100), (2026, 130))]
        new = self.OLD + [("HKEN27", self.OWN, "KEN", "2027-01-01", "2027-12-31")]
        rec = self.plans(new, "2027-01-04", needs)[0]["HKEN27"]
        n = rec["needs"]
        self.assertEqual((n["year"], n["people_in_need"], n["carried"]), (2026, 130, True))
        self.assertIsNone(n["people_in_need_prior_year"])
        self.assertIsNone(n["people_in_need_change"])
        self.assertIsNone(feed.rule("hapi", rec, "2027-01-04T00:00:00Z"))   # 130 against 100 is not judged again
        text = feed.hapi_summary(rec)
        self.assertIn("The 2027 needs figure is not published yet. The 2026 figures counted 130 people in need.", text)
        self.assertNotIn("RL-IND-3", text)
        published = needs + [{**needs[0], "reference_period_start": "2027-01-01", "population": 170}]
        n = self.plans(new, "2027-01-04", published)[0]["HKEN27"]["needs"]
        self.assertEqual((n["year"], n["people_in_need"], n["people_in_need_prior_year"]), (2027, 170, 130))
        self.assertNotIn("carried", n)

    def test_the_request_reaches_the_year_before_a_kept_plan(self):
        self.assertEqual([hapi.read_from(date.fromisoformat(d)) for d in
                          ("2026-12-31", "2027-01-01", "2027-03-31", "2027-04-01")],
                         ["2025-01-01", "2025-01-01", "2025-01-01", "2026-01-01"])


class Thresholds(unittest.TestCase):
    GEN = "2026-11-16T12:00:00Z"   # window starts 2026-08-18

    def pc(self, n, p, appeals=None):
        return {"emergencies_last_90_days": n, "appeals_last_90_days": n if appeals is None else appeals,
                "tail_probability": p, "mean_per_90_days": 0.3, "baseline_window": "2016-11-16 to 2026-08-17",
                "emergencies_in_baseline": 12, "appeals_in_baseline": 12, "anticipatory_last_90_days": 0}

    def test_ind1(self):
        r = {"country": "XX", "start_date": "2026-10-01", "place_context": self.pc(2, 0.005)}
        self.assertEqual(feed.rule("ifrc", r, self.GEN)["indicator"], "RL-IND-1")
        self.assertIsNone(feed.rule("ifrc", {**r, "place_context": self.pc(1, 0.0001)}, self.GEN))  # one emergency
        # one emergency with two appeals is still one
        self.assertIsNone(feed.rule("ifrc", {**r, "place_context": self.pc(1, 0.0001, appeals=2)}, self.GEN))
        # a lane's last good copy from before relief-0.5 has only the appeal count its probability was worked from
        old = {"appeals_last_90_days": 2, "tail_probability": 0.005, "mean_per_90_days": 0.3,
               "baseline_window": "2016-11-16 to 2026-08-17", "appeals_in_baseline": 12}
        self.assertEqual(feed.rule("ifrc", {**r, "place_context": old}, self.GEN)["indicator"], "RL-IND-1")
        self.assertIn("XX has had 2 IFRC appeals start in the last 90 days", feed.place_text("XX", old))
        self.assertIsNone(feed.rule("ifrc", {**r, "place_context": self.pc(3, 0.01)}, self.GEN))    # not below 1%
        self.assertIsNone(feed.rule("ifrc", {**r, "start_date": "2026-08-17"}, self.GEN))           # before window
        self.assertIsNotNone(feed.rule("ifrc", {**r, "start_date": "2026-08-18"}, self.GEN))
        self.assertIsNone(feed.rule("ifrc", {**r, "place_context": None}, self.GEN))

    def test_ind2(self):
        self.assertEqual(feed.rule("who", {"prior_notices_730_days": {"XX": 0, "YY": 3}}, self.GEN)["countries"],
                         ["XX"])
        self.assertIsNone(feed.rule("who", {"prior_notices_730_days": {"XX": 1}}, self.GEN))
        self.assertIsNone(feed.rule("who", {"prior_notices_730_days": None}, self.GEN))  # read too short
        self.assertIsNone(feed.rule("who", {"prior_notices_730_days": {}}, self.GEN))

    def test_ind3(self):
        r = {"country": "XX", "year": 2026, "needs": {"people_in_need": 125, "people_in_need_prior_year": 100}}
        self.assertEqual(feed.rule("hapi", r, self.GEN)["indicator"], "RL-IND-3")
        self.assertIsNone(feed.rule("hapi", {**r, "needs": {"people_in_need": 124, "people_in_need_prior_year": 100}},
                                    self.GEN))
        self.assertIsNone(feed.rule("hapi", {**r, "needs": {"people_in_need": 500, "people_in_need_prior_year": None}},
                                    self.GEN))
        self.assertIsNone(feed.rule("hapi", {**r, "needs": None}, self.GEN))

    def test_ind4(self):
        rep = reliefweb.attention(11, 18)       # 11 against 1.5 a week
        r = {"record": "country", "country": "XX", "reports": rep}
        self.assertEqual(feed.rule("reliefweb", r, self.GEN)["indicator"], "RL-IND-4")
        self.assertIsNone(feed.rule("reliefweb", {**r, "reports": reliefweb.attention(9, 0)}, self.GEN))   # under 10
        self.assertIsNone(feed.rule("reliefweb", {**r, "reports": reliefweb.attention(12, 120)}, self.GEN))  # usual
        self.assertIsNotNone(feed.rule("reliefweb", {**r, "reports": reliefweb.attention(10, 0)}, self.GEN))  # new


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for part in ("doctrine", "site_src"):
            shutil.copytree(ROOT / part, self.tmp / part)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def run_once(self, g=getter, keys=KEYS):
        snap = cli.collect(self.tmp, getter=g, now=NOW, keys=keys)
        cli.build_site(self.tmp)
        return snap

    def test_collect_build_check(self):
        snap = self.run_once()
        self.assertEqual({k: v["status"] for k, v in snap["lanes"].items()},
                         {"ifrc": "ok", "who": "ok", "hapi": "ok", "reliefweb": "ok",
                          "foodprices": "ok", "severity": "ok", "ecdc": "ok"})
        self.assertEqual(cli.check_all(self.tmp), [])
        doc = json.loads((self.tmp / "site" / "data" / "feed.geojson").read_text(encoding="utf-8"))
        regs = registers.ids(self.tmp / "doctrine")
        self.assertTrue(doc["features"])
        for f in doc["features"]:
            errs = [m for _, sev, m in contract.check(f, regs) if sev == "error"]
            self.assertEqual(errs, [], f["properties"]["id"])
        self.assertEqual(set(doc["health"]), {"ifrc-go-appeals", "who-don", "hdx-hapi", "reliefweb-api",
                                               "hdx-hapi-foodprices", "inform-severity", "ecdc-events"})
        lanes = {f["properties"]["id"].split("-")[1] for f in doc["features"]}
        self.assertEqual(lanes, {"IFRC", "WHO", "HAPI", "RW", "RWC", "FP", "SEV", "ECDC"})
        # The recorded week has Rwanda at 11 reports against 1.5 a week: an RL-IND-4 country item.
        rwc = [f["properties"] for f in doc["features"] if f["properties"]["id"].startswith("RL-RWC-")]
        self.assertTrue(rwc and all(p["tier"] == "anomaly" for p in rwc))
        self.assertEqual(snap["extra"]["hapi"]["licences"]["global-hpc-hno"]["read"], "live")

    def test_keys_never_recorded(self):
        snap = self.run_once()
        data = self.tmp / "data"
        recorded = (data / "raw" / "index.jsonl").read_text(encoding="utf-8") + (data / "snapshot.json").read_text(
            encoding="utf-8") + "".join(p.read_text(encoding="utf-8") for p in (self.tmp / "site" / "data").glob("*"))
        for k in KEYS.values():
            self.assertNotIn(k, recorded)
        self.assertTrue(any("api.reliefweb.int" in u for u in SEEN))
        self.assertEqual(cli.terms_scan(list((self.tmp / "site" / "data").glob("*")), keys=KEYS), [])
        self.assertTrue(snap["lanes"]["reliefweb"]["fetches"])

    def test_key_scrubbed_from_errors(self):
        snap = self.run_once(g=leaky)
        self.assertEqual(snap["lanes"]["reliefweb"]["status"], "failed")
        self.assertNotIn(KEYS["RELIEFWEB_APPNAME"], json.dumps(snap))
        self.assertIn("<key>", snap["lanes"]["reliefweb"]["error"])

    def test_missing_key_fails_only_that_lane(self):
        snap = self.run_once(keys={})
        st = {k: v["status"] for k, v in snap["lanes"].items()}
        self.assertEqual(st, {"ifrc": "ok", "who": "ok", "hapi": "failed", "reliefweb": "failed",
                              "foodprices": "failed", "severity": "ok", "ecdc": "ok"})
        self.assertIn("not set", snap["lanes"]["reliefweb"]["error"])
        self.assertEqual(cli.check_all(self.tmp), [])

    def test_licence_read_falls_back_to_recorded(self):
        snap = self.run_once(g=catalogue_down)
        self.assertEqual(snap["lanes"]["hapi"]["status"], "ok")
        self.assertTrue(all(v["read"].startswith("recorded") for v in snap["extra"]["hapi"]["licences"].values()))

    def test_anomaly_items_pass_contract_and_check(self):
        snap = self.run_once()
        gen = snap["generated_at"]
        ifrc_recent = [r for r in snap["records"]["ifrc"] if r["start_date"] >= feed.recent_from(gen)
                       and not r.get("past_end_date") and r.get("place_context")]
        self.assertTrue(ifrc_recent, "fixtures need an appeal in the 90-day window")
        target = ifrc_recent[0]
        target["place_context"] = {**target["place_context"], "emergencies_last_90_days": 3,
                                   "appeals_last_90_days": 3, "tail_probability": 0.002}
        who = [r for r in snap["records"]["who"] if r.get("prior_notices_730_days")]
        if who:
            who[0]["prior_notices_730_days"] = {cc: 0 for cc in who[0]["prior_notices_730_days"]}
        plan = next(r for r in snap["records"]["hapi"] if r.get("needs"))
        plan["needs"] = {**plan["needs"], "people_in_need": 200, "people_in_need_prior_year": 100}
        dis = snap["records"]["reliefweb"][0]
        dis["reports"] = reliefweb.attention(30, 12)
        cli.build_site(self.tmp, snapshot=snap)
        self.assertEqual(cli.check_all(self.tmp), [])
        doc = json.loads((self.tmp / "site" / "data" / "feed.geojson").read_text(encoding="utf-8"))
        regs = registers.ids(self.tmp / "doctrine")
        anomalies = [f for f in doc["features"] if f["properties"]["tier"] == "anomaly"]
        for rec in (target, plan, dis):
            self.assertTrue(any(f["properties"]["id"] == feed.item_id(rec["key"]) for f in anomalies), rec["key"])
        for f in anomalies:
            self.assertIn("baseline_ref", f["properties"])
            self.assertIn("nusual", f["properties"]["summary"])
            self.assertEqual([m for _, sev, m in contract.check(f, regs) if sev == "error"], [])
        # check fails a tier that disagrees with the thresholds.
        doc["features"][-1]["properties"]["tier"] = (
            "routine" if doc["features"][-1]["properties"]["tier"] == "anomaly" else "anomaly")
        (self.tmp / "site" / "data" / "feed.geojson").write_text(json.dumps(doc), encoding="utf-8")
        self.assertTrue(any("does not match" in e for e in cli.check_all(self.tmp)))

    def test_no_who_body_text_published(self):
        self.run_once()
        for p in (self.tmp / "site" / "data").glob("*"):
            txt = p.read_text(encoding="utf-8")
            self.assertNotIn("fixture: WHO notice text removed", txt, p.name)
            self.assertNotIn("paraeid", txt, p.name)
            self.assertNotIn("fixture: ReliefWeb", txt, p.name)   # ReliefWeb's disaster names never copied

    def test_terms_scan_catches_body(self):
        p = self.tmp / "bad.geojson"
        p.write_text('{"Overview": "<p paraeid=\\"x\\">t</p>"}', encoding="utf-8")
        self.assertTrue(cli.terms_scan([p]))
        for bad in ('{"description": "x"}', '{"ipc_phase": "3"}', '{"u": "https://reliefweb.int/disaster/x?appname=y"}',
                    '{"t": "' + KEYS["RELIEFWEB_APPNAME"] + '"}', '{"t": "[fixture: ReliefWeb name removed]"}'):
            p.write_text(bad, encoding="utf-8")
            self.assertTrue(cli.terms_scan([p], keys=KEYS), bad)

    def test_failed_lane_keeps_last_good_copy(self):
        first = self.run_once()
        second = cli.collect(self.tmp, getter=failing, now="2026-11-16T08:00:00Z", keys=KEYS)
        for lane in cli.LANES:
            st = second["lanes"][lane]
            self.assertEqual(st["status"], "failed")
            self.assertTrue(st["from_previous"])
            self.assertEqual(len(second["records"][lane]), len(first["records"][lane]))
            self.assertEqual(st["failures"], 1)
        cli.build_site(self.tmp)
        doc = json.loads((self.tmp / "site" / "data" / "feed.geojson").read_text(encoding="utf-8"))
        self.assertEqual({v["state"] for v in doc["health"].values()}, {"failing"})

    def test_no_made_up_data(self):
        snap = cli.collect(self.tmp, getter=failing, now=NOW, keys=KEYS)
        self.assertEqual(sum(len(v) for v in snap["records"].values()), 0)

    def test_who_lane_published_window(self):
        vals = json.loads((FIX / "who_p0.json").read_text(encoding="utf-8"))["value"]
        recs, extra = who_don.build(vals, date(2026, 11, 16))
        self.assertTrue(all(r["published_day"] >= "2025-11-16" for r in recs))
        self.assertEqual(extra["places_parsed"], extra["places_stated"])

    def test_contract_21_fields(self):
        snap = self.run_once()
        dis = snap["records"]["reliefweb"][0]
        dis["reports"] = reliefweb.attention(30, 12)
        cli.build_site(self.tmp, snapshot=snap)
        doc = json.loads((self.tmp / "site" / "data" / "feed.geojson").read_text(encoding="utf-8"))
        self.assertEqual(doc["contract_rev"], "2.2")
        self.assertEqual(doc["kit"], feed.KIT_VERSION)
        regs = registers.ids(self.tmp / "doctrine")
        for f in doc["features"]:
            p = f["properties"]
            self.assertEqual(p["subject_id"], p["id"])
            self.assertTrue(p.get("event_start"), p["id"])
            if p["tier"] == "anomaly":
                self.assertIsInstance(p["signal"]["value"], (int, float))
            self.assertEqual([m for _, sev, m in contract.check(f, regs) if sev == "error"], [], p["id"])
        records = snap["records"]["ifrc"]
        today = feed.build_feed(records, "2026-11-16T08:00:00Z")
        tomorrow = feed.build_feed(records, "2026-11-17T08:00:00Z")
        self.assertEqual({f["properties"]["subject_id"] for f in today["features"]},
                         {f["properties"]["subject_id"] for f in tomorrow["features"]})
        for f in doc["features"]:
            self.assertLessEqual(f["properties"]["data_as_of"], f["properties"]["published_at"])

    def test_ids_stable(self):
        self.assertEqual(feed.item_id("ifrc:8439"), feed.item_id("ifrc:8439"))
        self.assertTrue(feed.item_id("who:2026-DON626").startswith("RL-WHO-"))

    def test_event_ladder(self):
        """IFRC appeals and WHO notices are verified on their issuer's own report (kit event ladder, basis
        official); HAPI plans and ReliefWeb's disasters and counts are outside the ladder."""
        self.run_once()
        path = self.tmp / "site" / "data" / "feed.geojson"
        doc = json.loads(path.read_text(encoding="utf-8"))
        regs = registers.ids(self.tmp / "doctrine")
        issuer = {"IFRC": "ifrc-go-appeals", "WHO": "who-don"}
        seen = set()
        for f in doc["features"]:
            p = f["properties"]
            lane = p["id"].split("-")[1]
            seen.add(lane)
            self.assertEqual([m for _, sev, m in contract.check(f, regs) if sev == "error"], [], p["id"])
            if lane in issuer:
                c = p["corroboration"]
                self.assertEqual(ladder.state_of(f), "verified", p["id"])
                self.assertFalse(ladder.rests_on_claim(f))
                self.assertEqual({k: c[k] for k in ("state", "basis", "origins", "official", "rule")},
                                 {"state": "verified", "basis": "official", "origins": 1, "official": issuer[lane],
                                  "rule": ladder.rule()})
                self.assertEqual(c["official"], p["sources"][0]["id"])
                self.assertIsNone(c["confirmed_at"])
                self.assertIsNone(c["geolocation"])
                day = p["appeal"]["start_date"] if lane == "IFRC" else p["sources"][0]["published_at"][:10]
                self.assertEqual(c["first_reported_at"], min(f"{day}T00:00:00Z", p["published_at"]))
                self.assertEqual(c["verified_at"], c["first_reported_at"])
            else:
                self.assertNotIn("corroboration", p, p["id"])
                self.assertIsNone(ladder.state_of(f))
        self.assertEqual(seen, {"IFRC", "WHO", "HAPI", "RW", "RWC", "FP", "SEV", "ECDC"})
        # A report dated after the feed was made is held at the feed's time, never after it.
        late = feed.corroboration("ifrc", {"start_date": "2026-12-01"}, NOW)
        self.assertEqual((late["first_reported_at"], late["verified_at"]), (NOW, NOW))
        self.assertIsNone(feed.corroboration("hapi", {}, NOW))
        self.assertIsNone(feed.corroboration("reliefweb", {}, NOW))
        self.assertIsNone(feed.corroboration("foodprices", {}, NOW))
        self.assertIsNone(feed.corroboration("severity", {}, NOW))
        self.assertIsNone(feed.corroboration("ecdc", {}, NOW))
        # check fails an IFRC or WHO item without the member, and a measurement with one.
        ev = next(f for f in doc["features"] if f["properties"]["id"].startswith("RL-WHO-"))
        ms = next(f for f in doc["features"] if f["properties"]["id"].startswith("RL-HAPI-"))
        ms["properties"]["corroboration"] = ev["properties"].pop("corroboration")
        path.write_text(json.dumps(doc), encoding="utf-8")
        errs = cli.check_all(self.tmp)
        self.assertTrue(any(e.startswith(ev["properties"]["id"]) and "issuer's own report" in e for e in errs), errs)
        self.assertTrue(any(e.startswith(ms["properties"]["id"]) and "outside the event ladder" in e for e in errs),
                        errs)


class Retention(unittest.TestCase):
    """The append-only archives under history/ keep what the live view drops."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for part in ("doctrine", "site_src"):
            shutil.copytree(ROOT / part, self.tmp / part)
        self.snap = cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS)
        self.hist = self.tmp / "history"

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def lines(self, name):
        p = self.hist / f"{name}.jsonl"
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

    def test_past_end_and_closed_appeals_archived(self):
        archive.run(self.snap, self.hist)
        ids = {r["id"] for r in self.lines("appeals-index")}
        published = {r["appeal_id"] for r in self.snap["records"]["ifrc"]}
        past_end = {r["appeal_id"] for r in self.snap["records"]["ifrc"] if r.get("past_end_date")}
        self.assertTrue(past_end, "fixture has past-end appeals")
        self.assertTrue(past_end <= ids)
        self.assertTrue(published <= ids)
        self.assertEqual(len(ids), len(self.snap["archive"]["ifrc"]))
        self.assertGreaterEqual(len(ids), len(published))

    def test_old_who_notices_archived_without_body(self):
        archive.run(self.snap, self.hist)
        rows = self.lines("who-notices")
        self.assertGreater(len(rows), len(self.snap["records"]["who"]))
        self.assertEqual(len({r["id"] for r in rows}), len(rows))
        txt = (self.hist / "who-notices.jsonl").read_text(encoding="utf-8")
        for f in cli.WHO_BODY_FIELDS:
            self.assertNotIn(f'"{f}"', txt)

    def test_funding_and_weekly_counts(self):
        n = archive.run(self.snap, self.hist)
        self.assertEqual(n["funding"], len(self.snap["records"]["hapi"]))
        self.assertEqual(len(self.lines("reliefweb-counts")), 1)
        row = self.lines("reliefweb-counts")[0]["record"]
        self.assertTrue(row["countries"] and "description" not in json.dumps(row))
        txt = "".join((self.hist / f"{x}.jsonl").read_text(encoding="utf-8")
                      for x in ("appeals-index", "who-notices", "funding", "reliefweb-counts"))
        for k in ("appname=", "app_identifier="):
            self.assertNotIn(k, txt)

    def test_second_run_writes_nothing_and_change_appends(self):
        archive.run(self.snap, self.hist)
        before = {x: (self.hist / f"{x}.jsonl").read_bytes() for x in
                  ("appeals-index", "who-notices", "funding", "reliefweb-counts")}
        again = archive.run(self.snap, self.hist)
        self.assertEqual(again, {"appeals": 0, "who-notices": 0, "funding": 0, "reliefweb-counts": 0})
        for x, b in before.items():
            self.assertEqual((self.hist / f"{x}.jsonl").read_bytes(), b)
        # one appeal's funded amount moves, one plan's funding moves: one new line each, old lines untouched
        self.snap["archive"]["ifrc"][0]["amount_funded_chf"] += 1000
        self.snap["records"]["hapi"][0]["funding_usd"] += 5
        self.snap["generated_at"] = "2026-11-16T08:00:00Z"
        n = archive.run(self.snap, self.hist)
        self.assertEqual((n["appeals"], n["funding"], n["who-notices"], n["reliefweb-counts"]), (1, 1, 0, 0))
        for x in ("appeals-index", "funding"):
            self.assertTrue((self.hist / f"{x}.jsonl").read_bytes().startswith(before[x]))

    # --- IFRC appeals: counts and links in public, the records only in the private archive (24 Nov 2026) ---

    def test_public_history_holds_no_appeal_record(self):
        archive.run(self.snap, self.hist)
        self.assertFalse((self.hist / "appeals.jsonl").exists())
        rows = self.lines("appeals-index")
        self.assertTrue(rows)
        for r in rows:
            self.assertIn(set(r), ({"id", "seen_at", "hash", "url"}, {"id", "seen_at", "hash", "url", "regional"}))
            self.assertIs(r.get("regional", True), True)
            self.assertTrue(r["url"] is None or r["url"].startswith("https://go.ifrc.org/"))
        counts = json.loads((self.hist / "appeals-counts.json").read_text(encoding="utf-8"))
        self.assertEqual(counts["appeals"], len(self.snap["archive"]["ifrc"]))
        self.assertEqual(sum(n for k in ("by_country_start_year", "regional_by_recorded_country_start_year")
                             for v in counts[k].values() for n in v.values()), counts["appeals"])
        public = "".join(p.read_text(encoding="utf-8") for p in self.hist.glob("appeals*"))
        for field in ("amount_requested_chf", "amount_funded_chf", "people_targeted", "emergency_name", "code"):
            self.assertNotIn(f'"{field}"', public)

    def test_full_records_go_to_the_private_folder_with_the_old_format(self):
        private = self.tmp / "private"
        n = archive.run_full(self.snap, private)
        self.assertEqual(n, {"legacy": 0, "appeals": len(self.snap["archive"]["ifrc"])})
        rows = [json.loads(x) for x in (private / "appeals.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual(set(rows[0]), {"id", "seen_at", "hash", "record"})
        self.assertIn("amount_requested_chf", rows[0]["record"])
        self.assertEqual(archive.run_full(self.snap, private), {"legacy": 0, "appeals": 0})
        # the public index and the private file agree on every id and hash
        archive.run(self.snap, self.hist)
        self.assertEqual({(r["id"], r["hash"]) for r in rows}, {(r["id"], r["hash"]) for r in self.lines("appeals-index")})

    def test_old_public_file_folded_in_then_removed_only_when_all_of_it_is_held(self):
        # the old public file: this run's records as the old writer wrote them, plus an earlier version of one appeal
        old_dir = self.tmp / "old"
        archive.run_full(self.snap, old_dir)
        legacy = self.hist / "appeals.jsonl"
        self.hist.mkdir(parents=True, exist_ok=True)
        first = json.loads((old_dir / "appeals.jsonl").read_text(encoding="utf-8").splitlines()[0])
        earlier = json.dumps({**first, "hash": "0" * 16, "seen_at": "2026-11-01T00:00:00Z"}, sort_keys=True,
                             ensure_ascii=False, separators=(",", ":"))
        legacy.write_text(earlier + "\n" + (old_dir / "appeals.jsonl").read_text(encoding="utf-8"), encoding="utf-8",
                          newline="\n")
        want = legacy.read_text(encoding="utf-8").splitlines()
        # the private copy starts as an older copy of the public file (as seeded on 24 Nov), two lines short
        private = self.tmp / "private"
        private.mkdir()
        (private / "appeals.jsonl").write_text("\n".join(want[:-2]) + "\n", encoding="utf-8", newline="\n")
        with self.assertRaises(RuntimeError):
            archive.retire_legacy(private, legacy)
        self.assertTrue(legacy.exists(), "kept while the private copy lacks lines")
        n = archive.run_full(self.snap, private, legacy)
        self.assertEqual(n, {"legacy": 2, "appeals": 0})
        self.assertEqual((private / "appeals.jsonl").read_text(encoding="utf-8").splitlines(), want)
        # the public index takes the old file's lines too, with their own seen_at
        archive.run(self.snap, self.hist)
        idx = self.lines("appeals-index")
        self.assertEqual([(r["id"], r["hash"], r["seen_at"]) for r in idx],
                         [(r["id"], r["hash"], r["seen_at"]) for r in map(json.loads, want)])
        self.assertEqual(archive.retire_legacy(private, legacy), len(want))
        self.assertFalse(legacy.exists())
        self.assertEqual(archive.retire_legacy(private, legacy), 0)

    def test_private_folder_is_never_a_published_one(self):
        for bad in ("history/x", "site/data", "site_src"):
            self.assertEqual(cli.private_appeals("retire-legacy", self.tmp / bad, self.tmp), 1)
        self.assertEqual(cli.private_appeals("retire-legacy", self.tmp / "data" / "private" / "appeals", self.tmp), 0)

    def test_committed_history_matches_the_rule(self):
        # this repo's own history/: an index of the same shape, and no appeal record
        rows = [json.loads(x) for x in (ROOT / "history" / "appeals-index.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertTrue(rows)
        self.assertTrue(all(set(r) - {"regional"} == {"id", "seen_at", "hash", "url"} and r.get("regional", True) is True
                            for r in rows))

    def test_workflow_uploads_before_it_removes(self):
        wf = (ROOT / ".github" / "workflows" / "update.yml").read_text(encoding="utf-8")
        step = wf[wf.index("- name: History (history/"):wf.index("- name: Check again")]
        order = ["tic_archive.py restore --program relief --lane appeals", "relief.py archive-full",
                 "tic_archive.py put --program relief --lane appeals", "relief.py retire-legacy", "git add history"]
        at = [step.index(x) for x in order]
        self.assertEqual(at, sorted(at))
        self.assertIn("GH_TOKEN: ${{ secrets.TIC_ARCHIVE_TOKEN }}", step)
        # The full records go up only from the private folder; history/ has a lane of its own (public files only).
        self.assertIn("--lane appeals --src data/private/appeals", step)
        self.assertNotIn("--lane appeals --src history", wf)
        last = wf[wf.index("- name: Private archive (raw replies, to tic-archive)"):]
        self.assertIn("data/private/appeals-failed", last)

    def test_failed_lane_adds_nothing(self):
        failed = cli.collect(self.tmp, getter=failing, now="2026-11-16T08:00:00Z", keys=KEYS)
        n = archive.run(failed, self.tmp / "h2")
        self.assertEqual(sum(n.values()), 0)

    def test_live_outputs_unchanged(self):
        cli.build_site(self.tmp)
        self.assertNotIn("archive", json.loads((self.tmp / "site" / "data" / "snapshot.json").read_text(encoding="utf-8")))
        self.assertEqual(cli.check_all(self.tmp), [])
        doc = json.loads((self.tmp / "site" / "data" / "feed.geojson").read_text(encoding="utf-8"))
        self.assertTrue(all(not f["properties"].get("past_end_date") for f in doc["features"]))


class Regional(unittest.TestCase):
    """Regional and global IFRC appeals: GO records each under one country, often where it is run from."""
    # appeal id -> (code, the country GO records it under, the emergency's countries as GO lists them)
    CASES = {"3542": ("MGR65002", "HU", ["UA"]),         # Ukraine and impacted countries crisis
             "3732": ("MDRS1001", "KE", ["SD"]),         # Sudan Crisis Regional Population Movement
             "4434": ("MDRS1007", "UG", ["CD", "UG"])}   # EVD Regional Appeal

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for part in ("doctrine", "site_src"):
            shutil.copytree(ROOT / part, self.tmp / part)
        self.snap = cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS)
        cli.build_site(self.tmp)
        doc = json.loads((self.tmp / "site" / "data" / "feed.geojson").read_text(encoding="utf-8"))
        self.items = {f["properties"]["appeal"]["appeal_id"]: f for f in doc["features"] if f["properties"].get("appeal")}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_code_marks_regional(self):
        for code in ("MGR65002", "MDRS1001", "MDRS1007", "MDR42005", "MDR65002", "MDRTIGRAY", "MSS00003"):
            self.assertTrue(ifrc.is_regional(code), code)
        for code in ("MDRKE075", "MDRMG024", "MGRLB001", "MDRUA001", None, ""):
            self.assertFalse(ifrc.is_regional(code), code)

    def test_three_appeals_placed_by_their_emergency(self):
        for aid, (code, recorded, members) in self.CASES.items():
            f = self.items[aid]
            p = f["properties"]
            self.assertEqual(p["appeal"]["code"], code)
            self.assertTrue(p["appeal"]["regional"])
            self.assertEqual(p["appeal"]["recorded_country"], recorded)
            self.assertTrue(p["appeal"]["office"])
            self.assertEqual(p["countries"], members)
            self.assertIsNone(p["place_context"])
            self.assertEqual(p["tier"], "routine")
            self.assertTrue(p["summary"].startswith("IFRC launched a multi-country Emergency Appeal"))
            self.assertNotIn(f"Emergency Appeal for {feed._name(recorded)}", p["summary"])  # noqa: SLF001
            self.assertIn(f"records it under {feed._name(recorded)}", p["summary"])  # noqa: SLF001
            pts = f["geometry"]["coordinates"]
            self.assertEqual(1 if f["geometry"]["type"] == "Point" else len(pts), len(members))
        hu = self.items["3542"]["properties"]
        self.assertIn("GO lists the emergency's country as Ukraine.", hu["summary"])
        self.assertNotIn("HU", hu["countries"])
        # a country appeal is unchanged: placed in its own country
        own = [f["properties"] for a, f in self.items.items() if a not in self.CASES]
        self.assertTrue(own and all(not p["appeal"]["regional"] and "recorded_country" not in p["appeal"]
                                    and len(p["countries"]) == 1 for p in own))
        self.assertEqual(cli.check_all(self.tmp), [])

    def test_one_read_per_emergency(self):
        events = [f["url"] for f in self.snap["lanes"]["ifrc"]["fetches"] if "/api/v2/event/" in f["url"]]
        self.assertEqual(sorted(events), sorted(ifrc.EVENT_URL.format(id=e) for e in ("5854", "6479", "7937")))
        self.assertEqual(self.snap["extra"]["ifrc"]["emergencies_read"], 3)

    def test_regional_appeals_leave_the_host_baseline(self):
        today = date(2026, 11, 16)
        hist = [{"country": "HU", "start_date": "2026-11-01", "regional": True},
                {"country": "HU", "start_date": "2020-01-01", "regional": True},
                {"country": "HU", "start_date": "2026-10-01"}]
        ctx = ifrc.place_context(hist, today)["HU"]
        self.assertEqual((ctx["appeals_last_90_days"], ctx["appeals_in_baseline"]), (1, 0))
        self.assertNotIn("XX", ifrc.place_context([{"country": "XX", "start_date": "2026-11-01", "regional": True}],
                                                  today))
        # in the fixtures: Kenya's own count is its country appeals only, not the Sudan regional appeal
        start = self.snap["extra"]["ifrc"]["baseline_start"]
        ke = [r for r in self.snap["records"]["ifrc"] if r["country"] == "KE" and not r.get("regional")
              and r.get("place_context")]
        self.assertTrue(ke, "fixtures need a Kenya country appeal")
        pc = ke[0]["place_context"]
        own = {r["appeal_id"] for r in self.snap["archive"]["ifrc"]
               if r["country"] == "KE" and not r.get("regional") and start <= (r["start_date"] or "") <= NOW[:10]}
        self.assertEqual(pc["appeals_last_90_days"] + pc["appeals_in_baseline"], len(own))

    def test_history_gains_the_flag_and_old_lines_stay(self):
        hist = self.tmp / "history"
        hist.mkdir()
        old = archive.index_line("3542", "2026-11-19T03:33:58Z", "f5b67cb430d7c8cb", "https://go.ifrc.org/emergencies/5854")
        (hist / "appeals-index.jsonl").write_text(old + "\n", encoding="utf-8", newline="\n")
        archive.run(self.snap, hist)
        lines = (hist / "appeals-index.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(lines[0], old)
        self.assertNotIn("regional", json.loads(lines[0]))
        rows = [json.loads(x) for x in lines[1:]]
        flagged = {r["id"] for r in rows if r.get("regional")}
        self.assertTrue(set(self.CASES) <= flagged)
        self.assertEqual(flagged, {r["appeal_id"] for r in self.snap["archive"]["ifrc"] if r.get("regional")})
        self.assertTrue(all("regional" not in r for r in rows if r["id"] not in flagged))
        counts = json.loads((hist / "appeals-counts.json").read_text(encoding="utf-8"))
        self.assertIn("2022", counts["regional_by_recorded_country_start_year"]["HU"])
        self.assertNotIn("2022", counts["by_country_start_year"].get("HU", {}))


def event_fails(ev_id: str, reply: bytes | None = None):
    """A getter whose read of one GO emergency raises OSError (reply None) or answers with `reply`."""
    def g(url: str, timeout: int) -> bytes:
        if f"/api/v2/event/{ev_id}/" in url:
            if reply is None:
                raise OSError("timed out")
            return reply
        return getter(url, timeout)
    return g


class EmergencyReadFails(unittest.TestCase):
    """One GO emergency read failing must not turn the whole IFRC lane into its last good copy."""
    LATER = "2026-11-16T08:00:00Z"

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for part in ("doctrine", "site_src"):
            shutil.copytree(ROOT / part, self.tmp / part)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def ids(self, snap):
        return sorted(r["appeal_id"] for r in snap["records"]["ifrc"])

    def by_id(self, snap):
        return {r["appeal_id"]: r for r in snap["records"]["ifrc"]}

    def assert_lane_fresh(self, snap, now, want_ids):
        st = snap["lanes"]["ifrc"]
        self.assertEqual(st["status"], "ok")
        self.assertFalse(st["from_previous"])
        self.assertEqual(st["fetched_at"], now)
        self.assertEqual(self.ids(snap), want_ids)
        self.assertEqual(snap["extra"]["ifrc"]["emergencies_unread"], ["6479"])
        self.assertEqual(snap["extra"]["ifrc"]["emergencies_read"], 2)

    def first_run_ids(self):
        other = Path(tempfile.mkdtemp())
        try:
            snap = cli.collect(other, getter=getter, now=NOW, keys=KEYS)
            self.assertEqual(snap["extra"]["ifrc"]["emergencies_unread"], [])
            return self.ids(snap)
        finally:
            shutil.rmtree(other, ignore_errors=True)

    def test_failed_read_with_no_earlier_copy(self):
        want = self.first_run_ids()
        for reply in (None, b"{}", b"<html>Not found</html>"):   # times out; no countries key; not JSON
            snap = cli.collect(self.tmp, getter=event_fails("6479", reply), now=NOW, keys=KEYS)
            self.assert_lane_fresh(snap, NOW, want)
            recs = self.by_id(snap)
            self.assertEqual(recs["3732"]["countries"], [])
            self.assertTrue(recs["3732"]["countries_unread"])
            self.assertEqual(recs["3542"]["countries"], ["UA"])        # the other emergencies still read
            self.assertEqual(recs["4434"]["countries"], ["CD", "UG"])
            self.assertTrue(all("countries_unread" not in r for a, r in recs.items() if a != "3732"))
            if reply is not None:
                continue
            cli.build_site(self.tmp)
            doc = json.loads((self.tmp / "site" / "data" / "feed.geojson").read_text(encoding="utf-8"))
            p = next(f["properties"] for f in doc["features"]
                     if (f["properties"].get("appeal") or {}).get("appeal_id") == "3732")
            self.assertEqual(p["countries"], [])
            self.assertNotIn("GO lists no country", p["summary"])
            self.assertIn("could not read GO's emergency record", p["summary"])
            self.assertEqual(cli.check_all(self.tmp), [])
        # each pass starts from the snapshot the one before wrote, which also had no countries for 6479
        self.assertTrue(self.by_id(snap)["3732"]["countries_unread"])

    def test_failed_read_keeps_the_last_countries_read(self):
        want = self.ids(cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS))
        for now in (self.LATER, "2026-11-16T14:00:00Z"):    # twice: a kept copy is kept again
            snap = cli.collect(self.tmp, getter=event_fails("6479"), now=now, keys=KEYS)
            self.assert_lane_fresh(snap, now, want)
            r = self.by_id(snap)["3732"]
            self.assertEqual(r["countries"], ["SD"])
            self.assertNotIn("countries_unread", r)
        cli.build_site(self.tmp)
        doc = json.loads((self.tmp / "site" / "data" / "feed.geojson").read_text(encoding="utf-8"))
        p = next(f["properties"] for f in doc["features"]
                 if (f["properties"].get("appeal") or {}).get("appeal_id") == "3732")
        self.assertEqual(p["countries"], ["SD"])
        self.assertIn("GO lists the emergency's country as Sudan.", p["summary"])
        self.assertEqual(cli.check_all(self.tmp), [])


if __name__ == "__main__":
    unittest.main()
