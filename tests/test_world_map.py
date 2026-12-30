"""The page's map: country outlines projected and thinned at build time (relief/worldmap.py), and the page parts
that draw them. Offline, standard library.

    python -m unittest discover -s tests
"""
from __future__ import annotations

import importlib.util
import json
import math
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "doctrine" / "kit" / "python"))
sys.path.insert(0, str(ROOT / "tests"))

from relief import worldmap  # noqa: E402
from test_relief import KEYS, NOW, getter  # noqa: E402

_spec = importlib.util.spec_from_file_location("relief_cli_map", ROOT / "tools" / "relief.py")
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)

KIT = ROOT / "doctrine" / "kit" / "geo" / "countries.json"
PATH = re.compile(r"(M-?\d+(\.\d)?,-?\d+(\.\d)?(L-?\d+(\.\d)?,-?\d+(\.\d)?){2,}Z)+")


def rings_of(d: str) -> list[list[tuple[float, float]]]:
    return [[tuple(float(v) for v in pt.split(",")) for pt in part.split("L")] for part in d.strip("MZ").split("ZM")]


class Projection(unittest.TestCase):
    def test_frame(self):
        x, y = worldmap.project(0, 0)
        self.assertAlmostEqual(x, 500.0, places=6)
        self.assertAlmostEqual(worldmap.project(-180, 0)[0], 0.0, places=6)
        self.assertAlmostEqual(worldmap.project(180, 0)[0], 1000.0, places=6)
        self.assertAlmostEqual(worldmap.project(0, worldmap.LAT_TOP)[1], 0.0, places=6)
        self.assertAlmostEqual(worldmap.project(0, worldmap.LAT_BOTTOM)[1], worldmap.HEIGHT, places=1)
        self.assertLess(worldmap.project(0, 50)[1], y, "north is up")
        self.assertLess(worldmap.project(-30, 10)[0], worldmap.project(30, 10)[0], "east is right")

    def test_equal_area(self):
        # Equal Earth keeps areas: a small cell's drawn area falls with the cosine of its latitude, as on the globe.
        def cell(lat, step=0.5):
            ring = [worldmap.project(lon, la) for lon, la in ((10, lat), (10 + step, lat), (10 + step, lat + step), (10, lat + step))]
            return abs(worldmap.area(ring))
        base = cell(0) / math.cos(math.radians(0.25))
        for lat in (20, 45, 60, 75, -40):
            self.assertAlmostEqual(cell(lat) / math.cos(math.radians(lat + 0.25)) / base, 1.0, delta=0.005, msg=str(lat))


class Thinning(unittest.TestCase):
    def test_line_keeps_ends_and_what_stands_off_it(self):
        line = [(0, 0), (1, 0.01), (2, 0), (3, 2), (4, 0), (5, 0.02), (6, 0)]
        self.assertEqual(worldmap.thin(line, 0.35), [(0, 0), (2, 0), (3, 2), (4, 0), (6, 0)])
        self.assertEqual(worldmap.thin([(0, 0), (1, 1)], 0.35), [(0, 0), (1, 1)])
        self.assertEqual(worldmap.thin([(0, 0), (5, 0.1), (0, 0)], 0.35), [(0, 0), (5, 0.1), (0, 0)],
                         "a line that returns to its start keeps its far point")

    def test_ring_keeps_its_shape(self):
        square = [(0, 0), (5, 0), (10, 0), (10, 5), (10, 10), (5, 10), (0, 10), (0, 5), (0, 0)]
        out = worldmap.thin_ring(square)
        self.assertEqual(sorted(out), [(0, 0), (0, 10), (10, 0), (10, 10)])
        self.assertAlmostEqual(abs(worldmap.area(out)), 100.0)

    def test_marker_is_inside_a_crescent(self):
        c = [(0, 0), (10, 0), (10, 2), (2, 2), (2, 8), (10, 8), (10, 10), (0, 10)]
        x, y = worldmap.marker_point(c)
        self.assertTrue(worldmap.inside(x, y, c), (x, y))
        self.assertEqual(worldmap.marker_point([(0, 0), (4, 0), (4, 4), (0, 4)]), (2.0, 2.0))


class WorldFile(unittest.TestCase):
    """data/world.json as a build writes it, from the kit's countries."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        for part in ("doctrine", "site_src"):
            shutil.copytree(ROOT / part, cls.tmp / part)
        cls.snap = cli.collect(cls.tmp, getter=getter, now=NOW, keys=KEYS)
        cls.files = cli.build_site(cls.tmp)
        cls.text = cls.files["data/world.json"]
        cls.world = json.loads(cls.text)
        cls.by = {c["cc"]: c for c in cls.world["countries"]}
        cls.kit = json.loads(KIT.read_text(encoding="utf-8"))["countries"]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_file_is_written_small_and_the_same_every_build(self):
        self.assertEqual((self.tmp / "site" / "data" / "world.json").read_text(encoding="utf-8"), self.text)
        self.assertLess(len(self.text.encode("utf-8")), 220_000, "the map file stays small enough for a phone")
        self.assertEqual(self.text, worldmap.world_json(KIT))
        self.assertEqual(self.text, json.dumps(worldmap.build(self.kit, self.world["source"]), ensure_ascii=False,
                                               separators=(",", ":")) + "\n")
        self.assertEqual(self.world["viewbox"], [1000, worldmap.HEIGHT])
        self.assertIn("Natural Earth", self.world["source"])

    def test_every_country_is_drawn_once_inside_the_frame(self):
        self.assertEqual(sorted(self.by), sorted({c["cc"] for c in self.kit} - set(worldmap.LEFT_OUT)))
        self.assertEqual(len(self.by), len(self.world["countries"]))
        w, h = self.world["viewbox"]
        for cc, c in self.by.items():
            self.assertRegex(c["d"], PATH, cc)
            self.assertTrue(PATH.fullmatch(c["d"]), cc)
            for ring in rings_of(c["d"]):
                self.assertGreaterEqual(len(ring), 3, cc)
                for x, y in ring:
                    self.assertTrue(-1 <= x <= w + 1 and -1 <= y <= h + 1, (cc, x, y))
            x, y = c["at"]
            self.assertTrue(0 <= x <= w and 0 <= y <= h, (cc, x, y))

    def test_markers_sit_on_their_country(self):
        for cc, c in self.by.items():
            main = rings_of(c["d"])[0]
            xs, ys = [p[0] for p in main], [p[1] for p in main]
            x, y = c["at"]
            self.assertTrue(min(xs) - 0.2 <= x <= max(xs) + 0.2 and min(ys) - 0.2 <= y <= max(ys) + 0.2, cc)
        # Known places, to within a few map units: Kenya is on the equator east of Africa's middle, Chile is a
        # long thin country whose marker must still be on land, the United States' is in the lower 48.
        for cc, (lon, lat), slack in (("KE", (37.9, 0.5), 8), ("CL", (-71.0, -35.0), 40), ("US", (-98.0, 39.5), 25),
                                      ("SD", (30.0, 15.5), 12), ("FR", (2.5, 46.5), 10)):
            ex, ey = worldmap.project(lon, lat)
            x, y = self.by[cc]["at"]
            self.assertLess(math.hypot(x - ex, y - ey), slack, cc)

    def test_thinning_keeps_each_country_close_to_its_outline(self):
        # A country's largest outline keeps most of its drawn area after thinning (small islands may go).
        full: dict[str, float] = {}
        for c in self.kit:      # the kit lists a few codes twice (Australia and its island territories)
            for r in c["rings"]:
                a = abs(worldmap.area([worldmap.project(lon, lat) for lon, lat in r]))
                full[c["cc"]] = max(full.get(c["cc"], 0.0), a)
        self.assertGreater(len(self.kit), len(full), "the kit still lists a code twice: the merge is exercised")
        checked = 0
        for cc, a in full.items():
            if cc not in worldmap.LEFT_OUT and a > 20:
                self.assertAlmostEqual(abs(worldmap.area(rings_of(self.by[cc]["d"])[0])) / a, 1.0, delta=0.06, msg=cc)
                checked += 1
        self.assertGreater(checked, 80)

    def test_every_country_the_page_shades_or_marks_is_on_the_map(self):
        page = json.loads(self.files["data/snapshot.json"])
        wanted = {i["country"] for i in page["items"] if i["lane"] == "hapi"}
        wanted |= {c for i in page["items"] if i["lane"] == "who" for c in i.get("countries") or []}
        self.assertGreater(len(wanted), 10)
        self.assertEqual(sorted(wanted - set(self.by)), [])


class MapOnThePage(unittest.TestCase):
    def setUp(self):
        self.index = (ROOT / "site_src" / "index.html").read_text(encoding="utf-8")
        self.app = (ROOT / "site_src" / "app.js").read_text(encoding="utf-8")
        self.js = (ROOT / "site_src" / "map.js").read_text(encoding="utf-8")
        self.css = (ROOT / "site_src" / "style.css").read_text(encoding="utf-8")

    def test_map_is_drawn_from_the_sites_own_files(self):
        self.assertLess(self.index.index('<script src="map.js">'), self.index.index('<script src="app.js">'))
        self.assertIn('fetch("data/world.json")', self.app)
        self.assertRegex(self.index, r'<section class="card" id="map-card" aria-labelledby="map-h" hidden>')
        self.assertNotRegex(self.js, r"https?://(?!www\.w3\.org/2000/svg)", "no outside request, no map tiles")
        self.assertNotIn("innerHTML", self.js, "labels from data go in as text")

    def test_legend_steps_match_the_bins_and_have_colours(self):
        self.assertIn("share < 0.25 ? 4 : share < 0.5 ? 3 : share < 0.75 ? 2 : 1", self.js)
        steps = re.findall(r'<li><span class="mp-sw mp-f(\d)"></span>([^<]+)</li>', self.index)
        self.assertEqual(steps, [("4", "under 25% funded"), ("3", "25% to 49%"), ("2", "50% to 74%"), ("1", "75% or more"),
                                 ("0", "no current UN plan")])
        self.assertIn('<li><span class="mp-sw mp-fr"></span>in a regional plan, share unknown</li>', self.index)
        for mode in re.findall(r"#map-card \{([^}]*)\}", self.css):
            for name in ("--mp-none", "--mp-1", "--mp-2", "--mp-3", "--mp-4", "--mp-dot"):
                self.assertRegex(mode, name + r": #[0-9a-f]{6};")
        self.assertEqual(len(re.findall(r"#map-card \{", self.css)), 2, "light and dark each choose their own steps")
        for n in "1234":
            self.assertIn(f"path.mp-f{n}, circle.mp-f{n} {{ fill: var(--mp-{n}); }}", self.css)
            self.assertIn(f".mp-sw.mp-f{n} {{ background: var(--mp-{n}); }}", self.css)

    def test_figures_are_reachable_without_the_map(self):
        self.assertIn('<a href="#sec-plans">Plans</a>', self.index)
        self.assertIn('<a href="#sec-outbreaks">Outbreaks</a>', self.index)
        self.assertIn("does not mean no need", self.index)


if __name__ == "__main__":
    unittest.main()
