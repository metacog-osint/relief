"""A passing server error is tried again; every other failure is raised at once. No network, no waiting."""
from __future__ import annotations

import contextlib
import io
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from relief import fetch  # noqa: E402

URL = "https://example.org/page?offset=0"


def http_error(code):
    return urllib.error.HTTPError(URL, code, "error", {}, None)


class Retry(unittest.TestCase):
    def run_with(self, replies, waits=fetch.RETRY_WAITS):
        """(result or the exception, calls made, seconds slept, log) for a server giving these replies in turn."""
        replies, calls, slept, log = list(replies), [], [], io.StringIO()

        def once(url, timeout, headers):
            calls.append((url, timeout, headers))
            r = replies.pop(0)
            if isinstance(r, Exception):
                raise r
            return r

        with contextlib.redirect_stderr(log):
            try:
                out = fetch.get_again("hdx-hapi", URL, 9, {"X-Key": "secret"}, waits, once, slept.append)
            except Exception as exc:
                out = exc
        return out, calls, slept, log.getvalue()

    def test_a_passing_error_is_tried_again_with_the_same_request(self):
        for code in (500, 502, 503, 504):
            out, calls, slept, log = self.run_with([http_error(code), b"ok"])
            self.assertEqual((out, slept), (b"ok", [5]))
            self.assertEqual(calls, [(URL, 9, {"X-Key": "secret"})] * 2)
            self.assertIn(f"HTTP {code}", log)

    def test_the_last_try_raises_the_error(self):
        out, calls, slept, _ = self.run_with([http_error(503)] * 3)
        self.assertEqual((out.code, len(calls), slept), (503, 3, [5, 20]))

    def test_other_failures_are_not_tried_again(self):
        for err in (http_error(401), http_error(403), http_error(404), http_error(429), TimeoutError("slow")):
            out, calls, slept, _ = self.run_with([err, b"never"])
            self.assertIs(out, err)
            self.assertEqual((len(calls), slept), (1, []))

    def test_the_log_carries_no_address_and_no_key(self):
        log = self.run_with([http_error(503), b"ok"])[3]
        self.assertNotIn("example.org", log)
        self.assertNotIn("secret", log)

    def test_a_source_is_tried_once_unless_it_asks_for_more(self):
        with mock.patch.object(fetch, "get", side_effect=http_error(503)) as get, \
                self.assertRaises(urllib.error.HTTPError):
            fetch.fetch("who-don", URL, None, "json")
        self.assertEqual(get.call_count, 1)

    def test_fetch_uses_the_waits_it_is_given(self):
        with mock.patch.object(fetch, "get", side_effect=[http_error(500), b"{}"]) as get, \
                contextlib.redirect_stderr(io.StringIO()):
            body, rec = fetch.fetch("hdx-hapi", URL, None, "json", waits=(0,))
        self.assertEqual((body, rec["url"], get.call_count), (b"{}", URL, 2))


if __name__ == "__main__":
    unittest.main()
