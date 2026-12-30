"""The page a reader sees: the method document rendered as a page of the site, and the parts of index.html, app.js
and style.css that say what is unusual today. Offline, standard library.

    python -m unittest discover -s tests
"""
from __future__ import annotations

import importlib.util
import re
import shutil
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "doctrine" / "kit" / "python"))
sys.path.insert(0, str(ROOT / "tests"))

from relief import marks, methodpage  # noqa: E402
from test_relief import KEYS, NOW, getter  # noqa: E402

_spec = importlib.util.spec_from_file_location("relief_cli_page", ROOT / "tools" / "relief.py")
cli = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cli)

SRC = ROOT / "site_src"
METHOD_MD = (ROOT / "doctrine" / "method.md").read_text(encoding="utf-8")
INDICATORS = {"RL-IND-1", "RL-IND-2", "RL-IND-3", "RL-IND-4", "RL-IND-5", "RL-IND-6"}


class Outline(HTMLParser):
    """Tags, attributes and text of a page, and whether every tag that must close does."""
    VOID = {"meta", "link", "br", "hr", "img", "input"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tags, self.stack, self.errors, self.text = [], [], [], []
        self.by_tag: dict[str, list[str]] = {}

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag not in self.VOID:
            self.stack.append(tag)
            self.text.append("")

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"</{tag}> closes {self.stack[-1] if self.stack else 'nothing'}")
            return
        self.stack.pop()
        self.by_tag.setdefault(tag, []).append(self.text.pop())

    def handle_data(self, data):
        for k in range(len(self.text)):
            self.text[k] += data


def outline(page: str) -> Outline:
    o = Outline()
    o.feed(page)
    o.close()
    return o


class MethodPage(unittest.TestCase):
    """doctrine/method.md is published as a page with the site's header, not only as raw Markdown."""

    @classmethod
    def setUpClass(cls):
        cls.page = methodpage.render(METHOD_MD)
        cls.o = outline(cls.page)

    def test_page_is_well_formed_and_has_the_site_header(self):
        self.assertEqual(self.o.errors, [])
        self.assertEqual(self.o.stack, [])
        scripts = [a for t, a in self.o.tags if t == "script"]
        self.assertEqual([a.get("src") for a in scripts],
                         ["../tic-nav.js", "https://static.cloudflareinsights.com/beacon.min.js"])
        self.assertEqual(scripts[0].get("data-current"), "relief")
        sheets = [a.get("href") for t, a in self.o.tags if t == "link" and a.get("rel") == "stylesheet"]
        self.assertEqual(sheets, ["../style.css", "../tic-nav.css", "../tic-shell.css"])
        for rel in sheets + ["../tic-nav.js"]:
            self.assertTrue((SRC / rel[3:]).is_file(), rel)
        hrefs = [a.get("href") for t, a in self.o.tags if t == "a"]
        self.assertIn("../", hrefs, "a way back to the page")
        self.assertIn("method.md", hrefs, "the Markdown stays one link away")

    def test_no_inline_style_or_script(self):
        # The site's Content-Security-Policy is style-src 'self', and script-src 'self' plus the page view counter.
        self.assertFalse([a for t, a in self.o.tags if "style" in a or any(k.startswith("on") for k in a)])
        self.assertNotIn("style", [t for t, _ in self.o.tags])
        self.assertEqual([t for t in self.o.by_tag.get("script", []) if t.strip()], [])

    def test_every_heading_bullet_and_paragraph_is_rendered(self):
        lines = METHOD_MD.splitlines()
        title = [ln[2:].strip() for ln in lines if ln.startswith("# ")]
        self.assertEqual(self.o.by_tag["h1"], title)
        self.assertEqual(self.o.by_tag["title"], [title[0] + " · Relief"])
        heads = [ln[3:].strip() for ln in lines if ln.startswith("## ")]
        self.assertEqual(self.o.by_tag["h2"], heads)
        self.assertEqual(len(self.o.by_tag["li"]), sum(1 for ln in lines if ln.startswith("- ")))
        ids = [a["id"] for t, a in self.o.tags if t == "h2"]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertIn("how-unusual-for-this-place", ids)
        # Every word of the document is on the page: nothing is dropped by the renderer.
        def words(s):
            return re.findall(r"[A-Za-z0-9]+", s)
        md_text = re.sub(r"\]\([^)]*\)", "]", METHOD_MD)          # a link's address is in its href, not its text
        article = self.page[self.page.index("<article"):self.page.index("</article>") + len("</article>")]
        shown = words(outline(article).by_tag["article"][0]) + words(title[0])
        self.assertEqual(sorted(words(md_text)), sorted(shown))

    def test_no_markdown_is_left_in_the_text(self):
        article = self.page[self.page.index("<article"):self.page.index("</article>") + len("</article>")]
        text = outline(article).by_tag["article"][0]
        for mark in ("**", "`", "](", "\n- ", "\n#"):
            self.assertNotIn(mark, text, f"Markdown {mark!r} is shown as text: teach relief/methodpage.py the construct")
        self.assertGreater(len(self.o.by_tag["strong"]), 10)
        self.assertGreater(len(self.o.by_tag["code"]), 10)

    def test_links_are_https_or_the_sites_own_files(self):
        for t, a in self.o.tags:
            if t == "a":
                self.assertRegex(a["href"], r"^(https://|\.\./|method\.md$|validation\.html$|#)", a["href"])
                if a["href"].startswith("https://"):
                    self.assertTrue(a["href"].startswith(cli.ALLOWED_URL_PREFIXES + ("https://github.com/metacog-osint/relief",)), a["href"])

    def test_inline_text_is_escaped_and_code_is_left_alone(self):
        self.assertEqual(methodpage.inline("a < b & `x < **y**` **c**"),
                         "a &lt; b &amp; <code>x &lt; **y**</code> <strong>c</strong>")
        self.assertEqual(methodpage.inline('[ladder](https://example.org/a?b=1&c=2) "q"'),
                         '<a href="https://example.org/a?b=1&amp;c=2" rel="noopener">ladder</a> &quot;q&quot;')
        self.assertEqual(methodpage.inline("[x](javascript:alert(1))"), "[x](javascript:alert(1))")

    def test_a_bullet_keeps_its_paragraphs_and_a_blank_line_between_bullets_keeps_the_list(self):
        md = "# T\n\n- one\n  more\n\n  **Sub.** second\n\n- two\n\nAfter\n## H\n"
        _, inner = methodpage.body(md)
        self.assertEqual(inner, "<ul>\n<li><p>one more</p><p><strong>Sub.</strong> second</p></li>\n<li>two</li>\n</ul>\n"
                                '<p>After</p>\n<h2 id="h">H</h2>')
        self.assertEqual(methodpage.blocks("#notaheading\n-notabullet"), [("p", "#notaheading -notabullet")])


class BuiltPage(unittest.TestCase):
    """A build writes the method page, and the page's own script and markup agree with each other."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        for part in ("doctrine", "site_src"):
            shutil.copytree(ROOT / part, cls.tmp / part)
        cls.snap = cli.collect(cls.tmp, getter=getter, now=NOW, keys=KEYS)
        cls.files = cli.build_site(cls.tmp)
        cls.index = cls.files["index.html"]
        cls.app = cls.files["app.js"]
        cls.css = cls.files["style.css"]

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_method_page_is_built_and_linked(self):
        self.assertEqual(self.files["doctrine/method.html"], methodpage.render(METHOD_MD))
        self.assertTrue((self.tmp / "site" / "doctrine" / "method.html").is_file())
        hrefs = [a.get("href") for t, a in outline(self.index).tags if t == "a"]
        self.assertEqual(hrefs.count("doctrine/method.html"), 2)
        self.assertNotIn("doctrine/method.md", hrefs, "a browser shows the .md as raw text")
        self.assertIn("doctrine/validation.html", hrefs)
        for name in ("validation.html", "validation.json"):
            self.assertTrue((self.tmp / "site" / "doctrine" / name).is_file(), name)

    def test_every_element_the_script_looks_up_is_in_the_page(self):
        ids = {a["id"] for t, a in outline(self.index).tags if "id" in a}
        wanted = set(re.findall(r"""getElementById\(\s*["']([^"']+)["']\s*\)""", self.app))
        wanted |= set(re.findall(r"""(?:none|box|table|rest|sum|near): "([^"]+)\"""", self.app))
        self.assertGreater(len(wanted), 20)
        self.assertEqual(sorted(wanted - ids), [])
        for sec in set(re.findall(r'href="#(sec-[a-z]+)"', self.app)):
            self.assertIn(sec, ids, "the reading links to a section of the page")

    def test_page_has_one_reading_and_every_stylesheet_it_names(self):
        o = outline(self.index)
        reading = [a for t, a in o.tags if a.get("id") == "reading"]
        self.assertEqual([a.get("class") for a in reading], ["tic-reading"])
        self.assertIn('getElementById("reading").innerHTML', self.app)
        for t, a in o.tags:
            if t == "link" and a.get("rel") == "stylesheet":
                self.assertIn(a["href"], self.files)
        self.assertIn(".tic-reading", self.files["tic-shell.css"])
        self.assertEqual(self.css.count(".tic-data"), 0, "the footer row's style comes from tic-shell.css alone")

    def test_reading_counts_rest_on_fields_every_item_carries(self):
        import json
        page = json.loads(self.files["data/snapshot.json"])
        seen = set()
        for i in page["items"]:
            self.assertIn(i["unusual"], INDICATORS | {None}, i["id"])
            self.assertIsInstance(i["in_feed"], bool)
            if i["unusual"] == "RL-IND-1":
                self.assertTrue(i["country"], i["id"])
            if i["unusual"] == "RL-IND-4":
                self.assertIn(i["record"], ("disaster", "country"), i["id"])
            seen.add(i["unusual"])
        self.assertGreater(len(seen - {None}), 1, "the recorded replies exercise more than one indicator")
        self.assertEqual(set(marks.SECTION), INDICATORS)
        self.assertEqual({m["id"] for m in page["marked"]},
                         {i["id"] for i in page["items"] if i["unusual"] and i["in_feed"]}, "the first tab lists every mark")
        ids = {a["id"] for t, a in outline(self.index).tags if "id" in a}
        for m in page["marked"] + page["reading"]:
            self.assertIn(m["section"], ids)

    def test_the_map_comes_before_the_figures_and_the_date_under_the_headline(self):
        at = [self.index.index(x) for x in ("<h1>", 'id="asof"', 'id="reading"', 'id="map-card"', 'id="tiles"', "data-tic-tabs")]
        self.assertEqual(at, sorted(at))
        visible = self.index[self.index.index("<h1>"):]
        self.assertTrue(visible[:visible.index("DREF")].endswith("Disaster Response Emergency Fund ("))

    def test_appeals_past_their_end_date_are_said_on_the_tile_that_leaves_them_out(self):
        self.assertIn("more are marked active but past their end date, and not counted", self.app)
        self.assertNotIn('["Marked active but past their end date"', self.app)
        self.assertRegex(self.css, r"\.tile \.n \{[^}]*order: -1")

    def test_rows_that_are_not_unusual_are_folded_and_the_column_does_not_read_as_a_forecast(self):
        self.assertNotIn("Chance of this many", self.app + self.index)
        self.assertIn(">How rare at its past rate</th>", self.app)
        self.assertNotIn("slice(0, 15).map", self.app, "the table no longer mixes 15 rows, unusual or not")
        o = outline(self.index)
        folded = {a["id"]: a for t, a in o.tags if t == "details" and a.get("class") == "rest"}
        self.assertEqual(sorted(folded), ["fp-rest", "rwc-rest", "sv-rest", "unusual-rest"])
        for a in folded.values():
            self.assertNotIn("open", a)

    def test_dates_on_the_funding_bars_do_not_break(self):
        self.assertEqual(len(re.findall(r'<span class="nw">\' \+ esc\(day\(a\.(?:start|end)_date\)\)', self.app)), 2)
        self.assertRegex(self.css, r"\.nw \{ white-space: nowrap; \}")


if __name__ == "__main__":
    unittest.main()
