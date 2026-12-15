"""Every action the workflows run is pinned to a full commit sha, so a moved tag cannot change what runs.
The one exception is the suite's own reusable privacy guard in metacog-osint/tic-doctrine, which follows @main."""
from __future__ import annotations

import re
import unittest
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
USES = re.compile(r"^\s*(?:-\s*)?uses:\s*([^\s#]+)", re.M)
SHA = re.compile(r"@[0-9a-f]{40}$")
OWN_GUARD = "metacog-osint/tic-doctrine/.github/workflows/privacy-guard.yml@main"


class WorkflowPinsTest(unittest.TestCase):
    def test_actions_pinned_by_sha(self):
        refs = [(p.name, m) for p in sorted(WORKFLOWS.glob("*.yml"))
                for m in USES.findall(p.read_text(encoding="utf-8"))]
        self.assertTrue(refs, "no uses: lines found")
        loose = [f"{name}: {ref}" for name, ref in refs if ref != OWN_GUARD and not SHA.search(ref)]
        self.assertEqual(loose, [])


if __name__ == "__main__":
    unittest.main()
