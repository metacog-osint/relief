"""What the page says when a source fails, and what it leaves out of WHO's notices. Offline, standard library.

    python -m unittest discover -s tests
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
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "doctrine" / "kit" / "python"))
sys.path.insert(0, str(ROOT / "tests"))

from relief import feed, who_don  # noqa: E402
from test_feed_parsers import cli  # noqa: E402

APP = (ROOT / "site_src" / "app.js").read_text(encoding="utf-8")


class FailedSource(unittest.TestCase):
    def test_errors_in_plain_words(self):
        for raw, said in {
            "HTTPError: HTTP Error 503: Service Unavailable": "the publisher's server returned an error",
            "HTTPError: HTTP Error 403: Forbidden": "the publisher's server refused the request",
            "HTTPError: HTTP Error 429: Too Many Requests": "the publisher's server asked for fewer requests",
            "TimeoutError: The read operation timed out": "the publisher's server did not answer in time",
            "URLError: <urlopen error [Errno -2] Name or service not known>": "the publisher's server could not be reached",
            "RuntimeError: RELIEFWEB_APPNAME is not set": "the access key for this source was not available",
            "ValueError: WHO DON read only 3 notices": "the publisher's reply was not in the expected form",
        }.items():
            self.assertEqual(feed.error_text(raw), said)

    @unittest.skipUnless(shutil.which("node"), "needs Node")
    def test_the_page_prints_no_raw_error(self):
        gen = "2026-12-30T18:39:49Z"
        snap = {"generated_at": gen, "method_version": feed.METHOD, "extra": {}, "lanes": {
            "foodprices": {"status": "failed", "error": "HTTPError: HTTP Error 503: Service Unavailable",
                           "from_previous": True, "fetched_at": "2026-12-30T14:01:10Z", "items": 47}}}
        page = cli.page_data(snap, [], feed.build_feed([], gen))
        body = APP[APP.index("  function lanes() {"):APP.index("  function render() {")]
        run = ("const S = " + json.dumps(page) + ", el = {}; const document = { getElementById: () => el };\n"
               "const esc = String, num = String, when = String;\n" + body + "\nlanes(); console.log(el.innerHTML);")
        out = subprocess.run(["node", "-e", run], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertNotIn("HTTP", out.stdout.replace("HDX HAPI", ""))
        self.assertIn("the publisher's server returned an error", out.stdout)
        self.assertIn("last good copy from 2026-12-30T14:01:10Z", out.stdout)


class ActivityReport(unittest.TestCase):
    def test_whos_yearly_report_is_archived_and_not_published(self):
        def notice(n, title):
            return {"DonId": f"DON{n}", "Title": title, "PublicationDate": "2026-05-01T10:00:00Z", "UrlName": f"don{n}"}
        values = [notice(1, "WHO\u2019s Global Public Health Intelligence Activities \u2013 2025"),
                  notice(2, "Cholera \u2013 Global situation"), notice(3, "Nipah virus infection - India")]
        recs, extra = who_don.build(values, date(2026, 12, 30))
        self.assertEqual(sorted(r["don_id"] for r in recs), ["DON2", "DON3"])
        self.assertEqual(extra["activity_reports_left_out"], 1)
        self.assertEqual(len(who_don.all_records(values)), 3)


if __name__ == "__main__":
    unittest.main()
