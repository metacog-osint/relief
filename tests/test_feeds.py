"""Subscribable feeds: the build writes Atom and JSON Feed files under site/feeds/ with the kit's builder, from the
same items as data/feed.geojson (recorded replies only), and the home page links them. Offline, standard library."""
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

import test_published_data as tpd  # noqa: E402  (its recorded-reply build and the CLI module)
from tic_doctrine import feeds  # noqa: E402


class Feeds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        for part in ("doctrine", "site_src"):
            shutil.copytree(ROOT / part, cls.tmp / part)
        tpd.cli.collect(cls.tmp, getter=tpd.getter, now=tpd.NOW, keys=tpd.KEYS)
        cls.files = tpd.cli.build_site(cls.tmp)
        out = cls.tmp / "site" / "feeds"
        cls.fc = json.loads((cls.tmp / "site" / "data" / "feed.geojson").read_text(encoding="utf-8"))
        cls.problems = feeds.check_dir(out)
        cls.index = json.loads((out / "index.json").read_text(encoding="utf-8"))
        cls.main = (out / "feed.xml").read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_every_file_is_valid_and_listed(self):
        self.assertEqual(self.problems, [])
        paths = {f["path"] for f in self.index["feeds"]}
        for p in ("feeds/feed.xml", "feeds/feed.json", "feeds/unusual.xml", "feeds/unusual.json"):
            self.assertIn(p, paths)
        for lane in tpd.cli.FEED_LANES:      # written even with no item from that lane
            self.assertIn(f"feeds/lane/{lane}.xml", paths)
            self.assertIn(f"feeds/lane/{lane}.json", paths)
        self.assertIn("feeds/index.json", self.files)   # build_site reports every file it writes

    def test_the_feeds_carry_the_items(self):
        n = {f["path"]: f["entries"] for f in self.index["feeds"]}
        items = self.fc["features"]
        self.assertTrue(items)
        self.assertEqual(n["feeds/feed.xml"], min(len(items), feeds.LIMIT))
        unusual = [f for f in items if f["properties"].get("tier") == "anomaly"]
        self.assertEqual(n["feeds/unusual.xml"], min(len(unusual), feeds.LIMIT))
        self.assertIn("https://relief.theintelligence.company/feeds/feed.xml", self.main)

    def test_every_item_lane_has_a_feed_and_the_feed_file_is_unchanged(self):
        lanes = {f["properties"]["id"].split("-")[1].lower() for f in self.fc["features"]}
        self.assertLessEqual(lanes, set(tpd.cli.FEED_LANES))
        self.assertTrue(all("feed_lane" not in f["properties"] for f in self.fc["features"]))

    def test_the_home_page_links_the_feeds(self):
        page = (ROOT / "site_src" / "index.html").read_text(encoding="utf-8")
        self.assertIn('type="application/atom+xml" title="Relief: new items and level changes" '
                      'href="feeds/feed.xml"', page)
        self.assertIn('<p class="subscribe">Subscribe:', page)
        for href in ("feeds/feed.xml", "feeds/feed.json", "feeds/unusual.xml", "feeds/lane/ifrc.xml",
                     "feeds/lane/who.xml", "feeds/lane/hapi.xml", "feeds/lane/rw.xml", "feeds/lane/rwc.xml", "feeds/index.json"):
            self.assertIn(f'href="{href}"', page)

    def test_check_all_accepts_the_feeds(self):
        self.assertEqual(tpd.cli.check_all(self.tmp), [])


if __name__ == "__main__":
    unittest.main()
