"""The ECDC public health events lane (relief/ecdc.py). Offline, standard library.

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

from relief import ecdc, feed  # noqa: E402
from test_relief import KEYS, NOW, getter  # noqa: E402
from tic_doctrine import contract, registers  # noqa: E402

_spec = importlib.util.spec_from_file_location("relief_cli_ecdc", ROOT / "tools" / "relief.py")
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)
FIX = ROOT / "tests" / "fixtures"


def card(event_id, day, title, status="Active", summary="Text ECDC wrote about the event."):
    badge = f'<span class="bg-info text-white badge">{status}</span>' if status else ""
    return (f'<div data-component-id="zika:card" class="ecdc-card ecdc-card--boxed"><div class="ecdc-card__body">'
            f'<span class="rounded-pill badge-outline-teal-700 badge">Outbreaks</span>{badge}'
            f'<p class="ecdc-card__title h5"><a href="/en/public-health-events/{event_id}/{day}" hreflang="en">'
            f'{title}</a></p><time datetime="{day}T12:00:00Z">{day}</time>'
            f'<div class="ecdc-card__description field--item"><div class="wysiwyg-content clearfix">{summary}</div>'
            f'</div></div></div>')


def page(cards, total=None):
    body = "\n".join(cards)
    return (f"<html><main><p>{len(cards) if total is None else total} results</p>{body}</main></html>").encode()


class Parse(unittest.TestCase):
    def test_fixture_page(self):
        entries, total = ecdc.parse_page((FIX / "ecdc_p0.html").read_bytes())
        self.assertEqual(total, len(entries))
        self.assertGreaterEqual(len(entries), ecdc.MIN_ENTRIES)
        for e in entries:
            self.assertRegex(e["event_id"], r"^\d{4}-[a-z]{2,5}-\d{5}$")
            self.assertTrue(e["url"].startswith(ecdc.BASE + "/en/public-health-events/"))
            self.assertEqual(e["event_type"], "Outbreaks")
            self.assertIn(e["status"], ("Active", None))
            self.assertLessEqual(e["update_day"], "2026-11-15")

    def test_entry_fields_and_no_summary(self):
        entries, total = ecdc.parse_page(page([card("2026-eip-00043", "2026-12-21", "Zika virus disease - Taiwan - 2026"),
                                               card("2026-evd-00029", "2026-08-13", "CCHF in Albania, 2026", status=None)]))
        self.assertEqual(total, 2)
        self.assertEqual(entries[0], {"event_id": "2026-eip-00043", "update_day": "2026-12-21",
                                      "title": "Zika virus disease - Taiwan - 2026", "event_type": "Outbreaks",
                                      "status": "Active", "published_at": "2026-12-21T12:00:00Z",
                                      "url": "https://www.ecdc.europa.eu/en/public-health-events/2026-eip-00043/2026-12-21"})
        self.assertIsNone(entries[1]["status"])
        self.assertNotIn("Text ECDC wrote", json.dumps(entries))

    def test_changed_page_refused(self):
        with self.assertRaises(ValueError):
            ecdc.parse_page(b"<html>nothing here</html>")

    def test_places(self):
        cases = {
            "Zika virus disease - Taiwan - 2026": ("Zika virus disease", ["TW"], []),
            "Nipah virus disease – India and Bangladesh – 2026": ("Nipah virus disease", ["IN", "BD"], []),
            "Marburg virus disease (MVD) – Ethiopia – 2025/26": ("Marburg virus disease (MVD)", ["ET"], []),
            "Ebola disease outbreak caused by Bundibugyo virus – Multi-country – 2026":
                ("Ebola disease outbreak caused by Bundibugyo virus", [], ["Multi-country"]),
            "Multi-country outbreak of Salmonella Strathcona - EU/EEA - 2023-2026":
                ("Multi-country outbreak of Salmonella Strathcona", [], ["EU/EEA"]),
            "Measles outbreak in Latvia 2026": ("Measles outbreak in Latvia 2026", ["LV"], []),
            "Invasive meningococcal disease - England - 2026": ("Invasive meningococcal disease", ["GB"], []),
            "Sudan virus disease - Uganda - 2026": ("Sudan virus disease", ["UG"], []),
        }
        for title, (disease, ccs, regions) in cases.items():
            r = ecdc.record([{"event_id": "2026-eip-00001", "update_day": "2026-12-01", "title": title,
                              "event_type": "Outbreaks", "status": "Active", "url": "u"}], True)
            self.assertEqual((r["disease"], r["countries"], r["regions"]), (disease, ccs, regions), title)
            self.assertTrue(r["place_parsed"], title)


class Build(unittest.TestCase):
    def test_groups_updates_by_event(self):
        entries, _ = ecdc.parse_page(page([
            card("2026-eip-00026", "2026-11-12", "Ebola disease – Multi-country – 2026"),
            card("2026-eip-00026", "2026-11-05", "Ebola disease – DRC – 2026"),
            card("2026-eip-00026", "2026-05-18", "Ebola disease – DRC – 2026"),
            card("2025-eip-00066", "2026-01-27", "Marburg virus disease – Ethiopia – 2025/26", status=None),
            card("2024-eip-00001", "2025-10-01", "Old event - Chad - 2025", status=None),
        ]))
        recs, extra = ecdc.build(entries, date(2026, 11, 16), complete=True)
        self.assertEqual([r["event_id"] for r in recs], ["2026-eip-00026", "2025-eip-00066"],
                         "an event last updated over a year ago is not published")
        ebola = recs[0]
        self.assertEqual((ebola["updates"], ebola["latest_update_day"], ebola["first_update_day"]),
                         (3, "2026-11-12", "2026-05-18"))
        self.assertEqual(ebola["title"], "Ebola disease – Multi-country – 2026", "the latest title")
        self.assertEqual(extra["events_read"], 3)
        self.assertEqual(extra["published"], 2)

    def test_items_are_routine_observations_outside_the_ladder(self):
        entries, _ = ecdc.parse_page((FIX / "ecdc_p0.html").read_bytes())
        recs, _ = ecdc.build(entries, date(2026, 11, 16), complete=True)
        regs = registers.ids(ROOT / "doctrine")
        for r in recs:
            f = feed.feature(r, NOW)
            p = f["properties"]
            self.assertTrue(p["id"].startswith("RL-ECDC-"))
            self.assertEqual((p["kind"], p["tier"]), ("observation", "routine"))
            self.assertNotIn("corroboration", p)
            self.assertLessEqual(p["data_as_of"], NOW)
            self.assertEqual(p["event_start"], f"{r['first_update_day']}T00:00:00Z")
            errs = [m for _, sev, m in contract.check(f, regs) if sev == "error"]
            self.assertEqual(errs, [], p["id"])
            self.assertIn("ECDC lists this outbreak", p["summary"])

    def test_incomplete_read_gives_no_event_start(self):
        r = ecdc.record([{"event_id": "2020-eip-00001", "update_day": "2026-11-01", "title": "SARS-CoV-2 variant "
                          "classification", "event_type": "Outbreaks", "status": "Active", "url": "u"}], False)
        self.assertNotIn("event_start", feed.event_times(r))
        self.assertIn("does not reach the first", feed.ecdc_summary({**r, "updates": 2}))



def _who(title, day, don="DON-1"):
    from relief import who_don
    return who_don.record({"Title": title, "PublicationDate": f"{day}T10:00:00Z", "DonId": don, "UrlName": don})


def _ecdc(title, first, last, eid="2026-eip-00001", updates=None):
    rows = [{"event_id": eid, "update_day": last, "title": title, "event_type": "Outbreaks", "status": "Active",
             "url": f"https://www.ecdc.europa.eu/en/news-events/{eid}-{last}"}]
    if first != last:
        rows.append({**rows[0], "update_day": first})
    r = ecdc.record(rows, True)
    if updates:
        r["updates"] = updates
    return r


class Joins(unittest.TestCase):
    def test_disease_keys(self):
        self.assertEqual(feed.disease_keys("Middle East respiratory syndrome coronavirus (MERS-CoV) - China"), {"mers"})
        self.assertEqual(feed.disease_keys("Avian influenza A(H5N1) human cases"), {"flu-h5n1"})
        self.assertEqual(feed.disease_keys("Influenza A(H5)"), set())
        self.assertEqual(feed.disease_keys("Arboviral diseases (chikungunya, dengue, Zika)"),
                         {"chikungunya", "dengue", "zika"})

    def test_same_disease_and_country_join_both_ways(self):
        w = _who("Middle East respiratory syndrome (MERS) - China", "2026-12-10")
        e = _ecdc("Middle East respiratory syndrome coronavirus (MERS-CoV) - China", "2026-12-01", "2026-12-21",
                  updates=3)
        doc = feed.build_feed([w, e], NOW)
        self.assertNotIn("ecdc_match", w)   # the caller's records are left as they were
        by = {f["properties"]["id"][:6]: f["properties"] for f in doc["features"]}
        wp, ep = by["RL-WHO"], by["RL-ECD"]
        self.assertEqual(wp["notice"]["ecdc_events"][0]["event_id"], "2026-eip-00001")
        self.assertIn("ECDC lists an event of the same disease naming China", wp["summary"])
        self.assertIn("3 updates, latest 21 Dec 2026, status active", wp["summary"])
        self.assertEqual(ep["ecdc_event"]["who_notices"][0]["published_day"], "2026-12-10")
        self.assertIn("WHO published a Disease Outbreak News notice of the same disease naming China on 10 Dec 2026",
                      ep["summary"])
        regs = registers.ids(ROOT / "doctrine")
        for f in doc["features"]:
            self.assertEqual([m for _, sev, m in contract.check(f, regs) if sev == "error"], [])

    def test_no_join_on_other_country_disease_or_time(self):
        e = _ecdc("Nipah virus disease - India", "2026-12-01", "2026-12-14")
        for w in (_who("Nipah virus infection - Bangladesh", "2026-12-10"),
                  _who("Dengue - India", "2026-12-10"),
                  _who("Nipah virus infection - India", "2026-05-01")):
            recs = [dict(w), dict(e)]
            feed.join_outbreaks(recs)
            self.assertNotIn("ecdc_match", recs[0], w["title"])
            self.assertNotIn("who_match", recs[1], w["title"])

    def test_bare_hyphen_title_joins(self):
        w = _who("Nipah virus infection-India", "2026-12-10")
        self.assertEqual(w["countries"], ["IN"])
        recs = [w, _ecdc("Nipah virus disease - India", "2026-12-01", "2026-12-14")]
        feed.join_outbreaks(recs)
        self.assertEqual(recs[0]["ecdc_match"][0]["countries"], ["IN"])


class Lane(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        for d in ("doctrine", "site_src"):
            shutil.copytree(ROOT / d, self.tmp / d)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_collect_build_check(self):
        snap = cli.collect(self.tmp, getter=getter, now=NOW, keys=KEYS)
        self.assertEqual(snap["lanes"]["ecdc"]["status"], "ok")
        self.assertTrue(snap["extra"]["ecdc"]["read_complete"])
        cli.build_site(self.tmp)
        self.assertEqual(cli.check_all(self.tmp), [])
        site = self.tmp / "site"
        for p in [site / "data" / "feed.geojson", site / "data" / "snapshot.json"]:
            txt = p.read_text(encoding="utf-8")
            self.assertNotIn("fixture: ECDC summary", txt)
            self.assertNotIn("ecdc-card", txt)
        self.assertTrue((site / "feeds" / "lane" / "ecdc.xml").exists())

    def test_terms_scan_catches_listing_markup(self):
        f = self.tmp / "leak.json"
        f.write_text('{"x": "<div class=\\"wysiwyg-content clearfix\\">text</div>"}', encoding="utf-8")
        self.assertTrue(any("ECDC listing HTML" in e for e in cli.terms_scan([f], keys={})))

    def test_default_view_is_filtered_by_relief(self):
        """ECDC's default view: every type, 25 a page, the same page whatever the page number."""
        cards = [card(f"2026-eip-{i:05d}", f"2026-11-{1 + i % 14:02d}", f"Event {i} - Chad - 2026") for i in range(12)]
        cards += [card(f"2023-irv-{i:05d}", f"2026-11-{1 + i % 14:02d}", f"Respiratory overview, week {i}, 2026")
                  .replace(">Outbreaks<", ">Periodic monitoring<") for i in range(13)]

        def default_view(url, timeout):
            if "ecdc.europa.eu" in url:
                return page(cards, total=680)
            return getter(url, timeout)
        snap = cli.collect(self.tmp, getter=default_view, now=NOW, keys=KEYS, only=["ecdc"])
        self.assertEqual(snap["lanes"]["ecdc"]["status"], "ok")
        ex = snap["extra"]["ecdc"]
        self.assertEqual((ex["filter_applied"], ex["read_complete"], ex["other_types_left_out"], ex["pages"]),
                         (False, False, 13, 2), "a page that adds nothing new ends the read")
        self.assertEqual(len(snap["records"]["ecdc"]), 12)
        self.assertTrue(all(r["event_type"] == "Outbreaks" for r in snap["records"]["ecdc"]))

    def test_short_read_fails_the_lane(self):
        def short(url, timeout):
            if "ecdc.europa.eu" in url:
                return page([card("2026-eip-00043", "2026-11-01", "Zika virus disease - Taiwan - 2026")])
            return getter(url, timeout)
        snap = cli.collect(self.tmp, getter=short, now=NOW, keys=KEYS, only=["ecdc"])
        self.assertEqual(snap["lanes"]["ecdc"]["status"], "failed")
        self.assertIn("only 1", snap["lanes"]["ecdc"]["error"])


if __name__ == "__main__":
    unittest.main()
