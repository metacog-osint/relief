"""Recompute the figures on Relief's validation page (doctrine/validation.md) into doctrine/validation.json.

    python tools/validate.py            # read IFRC GO, recompute everything, write doctrine/validation.json
    python tools/validate.py --offline  # Relief's own archives only (RL-IND-2 and RL-IND-4); keep the IFRC figures

The IFRC read is every appeal GO holds (about 10 calls). Only totals are written; the records are never saved.
--last and --through fix the end of the period, so a later run gives the same figures from the same records.
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "doctrine" / "kit" / "python"))

from relief import ifrc, validation  # noqa: E402

OUT = ROOT / "doctrine" / "validation.json"
LAST, THROUGH = "2026-12-28", "2026-W53"


def lines(name: str) -> list[dict]:
    with open(ROOT / "history" / name, encoding="utf-8") as fh:
        return [json.loads(ln) for ln in fh if ln.strip()]


def appeals() -> list[dict]:
    """Every appeal in IFRC GO, as Relief's records."""
    raw, url = [], ifrc.API + "?limit=500&ordering=-start_date&format=json"
    while url:
        req = urllib.request.Request(url, headers={"User-Agent": "relief-validation (public monitoring, non-commercial)"})
        with urllib.request.urlopen(req, timeout=90) as r:
            page, url, count = ifrc.parse_page(r.read())
        raw += page
    if len(raw) < count:
        raise SystemExit(f"read {len(raw)} of {count} appeals")
    return ifrc.all_records(raw, [])


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--last", default=LAST)
    ap.add_argument("--through", default=THROUGH)
    a = ap.parse_args(argv)
    last = date.fromisoformat(a.last)
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    notices = {r["id"]: r["record"] for r in lines("who-notices.jsonl")}
    doc = {"RL-IND-1": old.get("RL-IND-1") if a.offline else validation.appeals_backtest(appeals(), last),
           "RL-IND-2": validation.notices_rate(list(notices.values()), last),
           "RL-IND-4": validation.reports_check(lines("reliefweb-counts.jsonl"), a.through)}
    OUT.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(json.dumps(doc, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
