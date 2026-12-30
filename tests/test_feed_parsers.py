"""The upstream parsers given empty, malformed or odd replies: a broken reply fails its lane loudly, an odd record is
read the documented way or counted as left out, and no row disappears without a count. Offline, standard library.

    python -m unittest discover -s tests
"""
from __future__ import annotations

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

import importlib.util  # noqa: E402

from relief import feed, hapi, ifrc, iso, reliefweb, who_don  # noqa: E402
from test_relief import KEYS, NOW, getter  # noqa: E402

_spec = importlib.util.spec_from_file_location("relief_cli_parsers", ROOT / "tools" / "relief.py")
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)

ODD = json.loads((ROOT / "tests" / "fixtures" / "odd_replies.json").read_text(encoding="utf-8"))


def body(name: str) -> bytes:
    return json.dumps(ODD[name]).encode("utf-8")


class IfrcReplies(unittest.TestCase):
    def test_a_page_that_is_not_go_reply_fails(self):
        for name in ("ifrc_page_not_an_object", "ifrc_page_no_results"):
            with self.assertRaises(ValueError, msg=name):
                ifrc.parse_page(body(name))
        with self.assertRaises(ValueError):
            ifrc.parse_page(b"<html>maintenance</html>")

    def test_count_as_text_or_null(self):
        rows, nxt, count = ifrc.parse_page(body("ifrc_page_count_as_text"))
        self.assertEqual((len(rows), nxt, count), (2, None, 2))
        self.assertEqual(ifrc.parse_page(body("ifrc_page_count_null")), ([], None, 0))

    def test_paging_stops_loudly_when_go_states_more_than_was_read(self):
        page = json.dumps({"count": 5, "next": None, "results": [{"id": "1"}, {"id": "2"}]}).encode()
        with self.assertRaisesRegex(ValueError, "read 2 of 5"):
            cli._pages("ifrc-go-appeals", ifrc.ACTIVE_URL, None, lambda url, timeout: page)  # noqa: SLF001

    def test_paging_that_never_ends_fails(self):
        page = json.dumps({"count": 0, "next": ifrc.ACTIVE_URL, "results": []}).encode()
        with self.assertRaisesRegex(ValueError, "more than 3 pages"):
            cli._pages("ifrc-go-appeals", ifrc.ACTIVE_URL, None, lambda url, timeout: page, limit=3)  # noqa: SLF001

    def test_paging_follows_next_and_keeps_every_row(self):
        pages = {ifrc.ACTIVE_URL: {"count": 3, "next": "https://goadmin.ifrc.org/api/v2/appeal/?page=2",
                                   "results": [{"id": "1"}, {"id": "2"}]},
                 "https://goadmin.ifrc.org/api/v2/appeal/?page=2": {"count": 3, "next": None, "results": [{"id": "3"}]}}
        rows, recs, count = cli._pages("ifrc-go-appeals", ifrc.ACTIVE_URL, None,  # noqa: SLF001
                                       lambda url, timeout: json.dumps(pages[url]).encode())
        self.assertEqual(([r["id"] for r in rows], len(recs), count), (["1", "2", "3"], 2, 3))

    def test_appeals_with_no_usable_country_are_left_out_and_counted(self):
        odd = ODD["ifrc_appeals"]
        self.assertIsNone(ifrc.record(dict(odd["no_country"], code="MDRZZ901")))
        # a regional appeal with no country is kept, with none
        self.assertIsNone(ifrc.record(dict(odd["three_letter_country"], code="MDRS9002"))["country"])
        # GO's country is unusable, but the code names Kenya: placed by its code, GO's own country kept as none
        k = ifrc.record(odd["three_letter_country"])
        self.assertEqual((k["country"], k["country_from_code"], k["recorded_country"]), ("KE", True, None))
        odd = {**odd, "no_country": dict(odd["no_country"], code="MDRZZ901")}
        recs, extra = ifrc.build(list(odd.values()), [], date(2026, 11, 16))
        self.assertEqual((extra["no_country"], extra["placed_by_code"]), (1, 1))
        self.assertEqual(extra["published"] + extra["no_country"], len(odd))
        self.assertEqual(len(ifrc.all_records(list(odd.values()), [])), len(odd) - 1)

    def test_country_from_the_code_when_go_is_wrong_or_empty(self):
        case = ODD["ifrc_country_cases"]
        ids = ifrc.go_country_ids(list(case.values()))
        self.assertEqual(ids["MG"], 114)
        # GO says Mauritius, the code and IFRC's own name say Madagascar
        r = ifrc.record(case["wrong_country"], ids)
        self.assertEqual((r["country"], r["recorded_country"], r["country_from_code"]), ("MG", "MU", True))
        self.assertIsNone(r["country_name_ifrc"])
        self.assertEqual(r["url"], ifrc.COUNTRY_PAGE.format(id=114), "its link is Madagascar's GO page, not Mauritius's")
        self.assertEqual(ifrc.record(case["wrong_country"])["url"], ifrc.COUNTRY_PAGE.format(id=115))
        # GO's placeholder "IFRC" has no country code: the code places it
        r = ifrc.record(case["placeholder_country"], ids)
        self.assertEqual((r["country"], r["recorded_country"], r["country_from_code"]), ("BO", None, True))
        self.assertEqual(r["url"], ifrc.EMERGENCY_PAGE.format(id=81))
        # a national society working abroad: the name names GO's country too, so GO's country stands
        r = ifrc.record(case["society_abroad"], ids)
        self.assertEqual((r["country"], r["country_name_ifrc"]), ("SY", "Syrian Arab Republic"))
        self.assertNotIn("country_from_code", r)
        # two letters that are no country code (IFRC's older TP), and a code that agrees with GO: unchanged
        for key, cc in (("old_code", "TL"), ("own_country", "MG")):
            r = ifrc.record(case[key], ids)
            self.assertEqual(r["country"], cc)
            self.assertFalse({"country_from_code", "recorded_country"} & set(r), key)
        self.assertEqual([ifrc.code_country(c) for c in ("MDRKE075", "mdrke903", "MDRTP005", "MDRS1001", None)],
                         ["KE", "KE", None, None, None])
        # counted where it is placed: Madagascar has both appeals, Mauritius none
        recs, extra = ifrc.build(list(case.values()), [], date(2026, 12, 9))
        self.assertEqual(extra["placed_by_code"], 2)
        ctx = {r["country"]: r["place_context"] for r in recs}
        self.assertNotIn("MU", ctx)
        self.assertEqual(ctx["MG"]["appeals_in_baseline"], 2)
        # and said in the item
        gen = "2026-12-09T12:00:00Z"
        p = {f["properties"]["appeal"]["appeal_id"]: f["properties"] for f in
             (feed.feature(r, gen) for r in recs)}
        self.assertEqual((p["911"]["countries"], p["911"]["appeal"]["recorded_country"]), (["MG"], "MU"))
        self.assertIn("IFRC's code MDRMG911 places it in Madagascar; GO records it under Mauritius.", p["911"]["summary"])
        self.assertIn("GO records no country for it.", p["912"]["summary"])
        self.assertIsNone(p["912"]["appeal"]["recorded_country"])
        self.assertNotIn("recorded_country", p["915"]["appeal"])
        # the page can name the country GO records it under, though no item is placed there
        page = cli.page_data({"generated_at": gen, "method_version": feed.METHOD, "lanes": {}, "extra": {}}, recs,
                             feed.build_feed(recs, gen))
        self.assertEqual(page["country_names"]["MU"], "Mauritius")

    def test_odd_appeal_fields_read_the_documented_way(self):
        odd = ODD["ifrc_appeals"]
        r = ifrc.record(odd["lower_case_country"])
        self.assertEqual((r["country"], r["name"], r["amount_requested_chf"], r["funded_share"]), ("KE", "Padded name", 0.0, None))
        self.assertFalse(r.get("regional"))
        self.assertEqual(r["url"], ifrc.COUNTRY_PAGE.format(id=7))
        self.assertIsNone(r["end_date"])
        z = ifrc.record(odd["zero_requested"])
        self.assertIsNone(z["funded_share"], "no share is computed against a zero request")
        self.assertIsNone(z["emergency_name"])
        self.assertEqual(z["url"], ifrc.EMERGENCY_PAGE.format(id=77))
        g = ifrc.record(odd["regional_no_sector"])
        self.assertTrue(g["regional"])
        self.assertIsNone(g["office"])
        self.assertEqual((g["amount_requested_chf"], g["amount_funded_chf"], g["funded_share"]), (1000.5, 250.25, 0.25))
        self.assertEqual(g["emergency_id"], "78")

    def test_non_finite_amounts_read_as_missing(self):
        for bad in ("NaN", "nan", "Infinity", "-Infinity", "1e999", float("nan"), float("inf")):
            a = dict(ODD["ifrc_appeals"]["regional_no_sector"], amount_requested=bad, amount_funded=bad)
            r = ifrc.record(a)
            self.assertEqual((r["amount_requested_chf"], r["amount_funded_chf"], r["funded_share"]), (0.0, 0.0, None), bad)
            json.dumps(r, allow_nan=False)
        a = dict(ODD["ifrc_appeals"]["regional_no_sector"], amount_funded="NaN")
        r = ifrc.record(a)
        self.assertEqual((r["amount_requested_chf"], r["amount_funded_chf"], r["funded_share"]), (1000.5, 0.0, 0.0))

    def test_emergency_reply(self):
        with self.assertRaises(ValueError):
            ifrc.parse_event(body("ifrc_event_no_countries"))
        self.assertEqual(ifrc.parse_event(body("ifrc_event_odd_countries")), ["KE", "UG"])

    def test_a_broken_emergency_reply_fails_only_that_emergency(self):
        recs = [ifrc.record(ODD["ifrc_appeals"]["regional_no_sector"])]
        reads, unread = ifrc.add_countries(recs, lambda ev: body("ifrc_event_no_countries"))
        self.assertEqual((reads, unread), (0, ["78"]))
        self.assertEqual(recs[0]["countries"], [])
        self.assertTrue(recs[0]["countries_unread"])


class WhoReplies(unittest.TestCase):
    def test_a_reply_without_a_value_list_fails(self):
        for name in ("who_value_not_a_list", "who_no_value"):
            with self.assertRaises(ValueError, msg=name):
                who_don.parse_page(body(name))
        with self.assertRaises(UnicodeDecodeError):
            who_don.parse_page(b"\xff\xfe{}")

    def test_odd_notices(self):
        vals = ODD["who_values"]
        by = {r["key"]: r for r in map(who_don.record, vals[:3])}
        a = by["who:a-1"]
        self.assertEqual((a["title"], a["disease"], a["countries"], a["published_day"]),
                         ("Cholera - Malawi", "Cholera", ["MW"], "2026-10-01"))
        self.assertTrue(a["url"].endswith("/item/2026-cholera-malawi"))
        b = by["who:2026-DON900"]
        self.assertNotIn("�", b["title"])
        self.assertEqual(b["countries"], ["BR"])
        c = by["who:2026-DON901"]
        self.assertIsNone(c["published_day"])
        self.assertFalse(c["place_parsed"])
        self.assertEqual(c["countries"], [])

    def test_every_notice_with_an_id_reaches_the_archive_once(self):
        vals = ODD["who_values"]
        keys = [r["key"] for r in who_don.all_records(vals)]
        self.assertEqual(keys, ["who:2026-DON900", "who:2026-DON901", "who:a-1"])
        recs, extra = who_don.build(vals, date(2026, 11, 16))
        self.assertEqual(extra["read"], 3)
        # a notice with no date is archived but not published (it cannot be placed in the 365-day window)
        self.assertEqual({r["key"] for r in recs}, {"who:2026-DON900", "who:a-1"})
        self.assertEqual(extra["unread_places"], [])

    def test_too_few_notices_fail_the_lane(self):
        page = json.dumps({"value": ODD["who_values"]}).encode()
        with self.assertRaisesRegex(ValueError, "WHO DON read only"):
            cli._lane_who(None, NOW, lambda url, timeout: page, KEYS)  # noqa: SLF001


class HapiReplies(unittest.TestCase):
    def test_a_reply_without_a_data_list_fails(self):
        for name in ("hapi_no_data", "hapi_data_not_a_list"):
            with self.assertRaises(ValueError, msg=name):
                hapi.parse(body(name))

    def test_needs_rows_that_cannot_be_read_are_skipped(self):
        base = {"sector_code": "Intersectoral", "admin_level": 0, "category": "", "population_status": "INN",
                "location_code": "SDN", "reference_period_start": "2026-01-01", "population": 100}
        rows = [{**base, "population": None}, {**base, "location_code": "WLD"},
                {**base, "reference_period_start": None}, {**base, "category": "children"},
                {**base, "admin_level": 1}, {**base, "population_status": "AFF"}, {**base, "sector_code": "Health"}]
        self.assertEqual(hapi.needs_by_country(rows), {})
        got = hapi.needs_by_country(rows + [base, {**base, "population_status": "TGT", "population": 40}])
        self.assertEqual(got[("SD", 2026)]["people_in_need"], 100)
        self.assertEqual(got[("SD", 2026)]["people_targeted"], 40)

    def test_every_funding_row_left_out_is_counted(self):
        res = [{"resource_hdx_id": "r-open", "dataset_hdx_stub": "open-ds"},
               {"resource_hdx_id": "r-closed", "dataset_hdx_stub": "closed-ds"}]
        lic = {"open-ds": "cc-by-igo", "closed-ds": "cc-by-nc"}
        good = {"appeal_code": "HSDN26", "appeal_name": "Plan", "appeal_type": "Humanitarian response plan",
                "location_code": "SDN", "requirements_usd": 1000.0, "funding_usd": 250.0,
                "reference_period_start": "2026-01-01", "reference_period_end": "2026-12-31",
                "resource_hdx_id": "r-open"}
        rows = [good, {**good, "appeal_code": hapi.NOT_SPECIFIED}, {**good, "appeal_code": None},
                {**good, "location_code": "WLD"}, {**good, "requirements_usd": 0},
                {**good, "resource_hdx_id": "r-closed"}, {**good, "resource_hdx_id": "r-unknown"}]
        recs, extra = hapi.build(rows, [], res, lic, date(2026, 11, 16))
        self.assertEqual(len(recs), 1)
        self.assertEqual(extra["left_out"], {"licence": 2, "no_country": 1, "not_specified": 2, "no_requirement": 1, "ended": 0})
        self.assertEqual(sum(extra["left_out"].values()) + len(recs), extra["funding_rows_read"])
        self.assertEqual((recs[0]["funded_share"], recs[0]["country"]), (0.25, "SD"))

    def test_no_funding_reported_is_zero_not_missing(self):
        res = [{"resource_hdx_id": "r", "dataset_hdx_stub": "ds"}]
        row = {"appeal_code": "FX26", "appeal_type": "Flash appeal", "location_code": "HTI", "requirements_usd": 10.0,
               "funding_usd": None, "reference_period_start": "2026-03-01", "resource_hdx_id": "r"}
        recs, _ = hapi.build([row], [], res, {"ds": "cc-by"}, date(2026, 11, 16))
        self.assertEqual((recs[0]["funding_usd"], recs[0]["funded_share"]), (0, 0.0))


class ReliefWebReplies(unittest.TestCase):
    def test_a_reply_without_data_fails(self):
        with self.assertRaises(ValueError):
            reliefweb.parse(body("rw_no_data"))

    def test_a_facet_cut_short_fails_instead_of_undercounting(self):
        with self.assertRaisesRegex(ValueError, "cut short"):
            reliefweb.facets(ODD["rw_cut_short"])
        self.assertEqual(reliefweb.facets({"data": []}), {})

    def test_odd_disasters(self):
        dis = {"data": [{"fields": {"status": "ongoing"}},
                        {"id": 5, "fields": {"country": [{"iso3": "WLD"}, {"iso3": "hti"}],
                                             "primary_country": {"iso3": "HTI"}, "url_alias": "https://example.org/x",
                                             "type": [{"name": "Flood"}, {}]}}]}
        week = {"data": [], "embedded": {"facets": {"primary_country.iso3": {"data": [{"value": "wld", "count": 4},
                                                                                       {"value": "hti", "count": 2}]}}}}
        recs, extra = reliefweb.build(dis, week, {"data": []}, NOW)
        self.assertEqual(len(recs), 1, "a disaster with no id is skipped")
        r = recs[0]
        self.assertEqual((r["countries"], r["hazard"], r["types"]), (["HT"], "Flood", ["Flood"]))
        self.assertEqual(r["url"], "https://reliefweb.int/taxonomy/term/5", "only ReliefWeb's own disaster pages are linked")
        self.assertEqual(extra["not_a_country"], {"wld": 4})
        self.assertEqual([c["country"] for c in extra["countries"]], ["HT"])
        self.assertEqual(extra["reports_last_7_days"], 6)

    def test_lane_fails_when_reliefweb_lists_more_disasters_than_it_returned(self):
        def g(url, timeout):
            if "/disasters?" in url:
                doc = json.loads(getter(url, timeout))
                doc["totalCount"] = len(doc["data"]) + 1
                return json.dumps(doc).encode()
            return getter(url, timeout)
        with self.assertRaisesRegex(ValueError, "more current disasters"):
            cli._lane_reliefweb(None, NOW, g, KEYS)  # noqa: SLF001


class Codes(unittest.TestCase):
    def test_alpha3(self):
        self.assertEqual([iso.a2(x) for x in ("hti", " SDN ", "XKX", "WLD", "", None, 7)], ["HT", "SD", "XK", None, None, None, None])

    def test_feed_timestamps(self):
        self.assertEqual(feed._utc("2026-11-10 17:24:01+00:00"), "2026-11-10T17:24:01Z")  # noqa: SLF001
        self.assertEqual(feed._utc("2026-11-16 02:00:32.209021+00:00"), "2026-11-16T02:00:32Z")  # noqa: SLF001
        self.assertEqual(feed._utc("2026-11-17T05:33:17"), "2026-11-17T05:33:17Z")  # noqa: SLF001
        self.assertIsNone(feed._utc("2026-11-17"))  # noqa: SLF001
        self.assertIsNone(feed._utc(None))  # noqa: SLF001


class MalformedReplyInCollect(unittest.TestCase):
    """A reply that parses as JSON but is not the publisher's shape fails that lane only, and the lane keeps its
    last good copy rather than publishing nothing."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for part in ("doctrine", "site_src"):
            shutil.copytree(ROOT / part, self.tmp / part)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_who_reply_without_value_list(self):
        first = cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS)

        def broken(url, timeout):
            return body("who_value_not_a_list") if "who.int/api" in url else getter(url, timeout)
        second = cli.collect(self.tmp, getter=broken, now="2026-11-16T08:00:00Z", keys=KEYS)
        st = second["lanes"]["who"]
        self.assertEqual((st["status"], st["from_previous"]), ("failed", True))
        self.assertIn("no value list", st["error"])
        self.assertEqual(len(second["records"]["who"]), len(first["records"]["who"]))
        self.assertEqual(second["archive"].get("who"), None, "a failed lane adds nothing to the archive")
        self.assertEqual({k: v["status"] for k, v in second["lanes"].items() if k != "who"},
                         {"ifrc": "ok", "hapi": "ok", "reliefweb": "ok", "foodprices": "ok",
                          "severity": "ok", "ecdc": "ok"})
        cli.build_site(self.tmp)
        self.assertEqual(cli.check_all(self.tmp), [])

    def test_go_reply_that_is_html(self):
        def broken(url, timeout):
            return b"<html>502</html>" if "goadmin.ifrc.org/api/v2/appeal" in url else getter(url, timeout)
        snap = cli.collect(self.tmp, getter=broken, now=NOW, keys=KEYS)
        self.assertEqual(snap["lanes"]["ifrc"]["status"], "failed")
        self.assertEqual(snap["records"]["ifrc"], [], "no earlier copy, so no items, never made-up ones")


if __name__ == "__main__":
    unittest.main()
