"""The first tab's list of everything marked unusual, and "Today's reading" (relief/marks.py)."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from relief import foodprices, marks, reliefweb  # noqa: E402

GEN = "2026-12-30T20:00:00Z"


def who(day, **prior):
    return {"lane": "who", "key": f"who:{day}", "published_day": day, "disease": "Cholera", "countries": sorted(prior),
            "prior_notices_730_days": prior, "url": "https://www.who.int/x"}


def severity(cc, score, high):
    past = {f"2026-{m:02d}": high for m in range(1, 12)}
    return {"lane": "severity", "key": f"sev:{cc}", "country": cc, "url": "https://data.humdata.org/x",
            "severity": {"month": "2026-12", "score": score, "scale": "1-10", "trend": "Stable", "past": past,
                         "past_max": high, "past_months": 11, "last_updated": "2026-12-15"}}


def reports(week, before):
    return {"lane": "reliefweb", "record": "country", "key": "rwc:TR", "country": "TR", "countries": ["TR"],
            "reports": reliefweb.attention(week, before), "url": "https://reliefweb.int/country/tur"}


class Marks(unittest.TestCase):
    def test_newest_first_with_date_source_and_place(self):
        got = marks.build([who("2026-04-10", IT=0), severity("BD", 7.0, 6.9), who("2026-12-20", CN=0, KE=3),
                           reports(16, 45), who("2026-12-21", CD=19)], GEN)
        self.assertEqual([(m["day"], m["countries"], m["source"], m["indicator"]) for m in got],
                         [("2026-12-30", ["TR"], "ReliefWeb", "RL-IND-4"), ("2026-12-20", ["CN"], "WHO", "RL-IND-2"),
                          ("2026-12-15", ["BD"], "ACAPS", "RL-IND-6"), ("2026-04-10", ["IT"], "WHO", "RL-IND-2")])
        self.assertIn("16 reports on this country in 7 days, against an average of 3.8 a week", got[0]["what"])
        self.assertFalse(got[0]["row"], "a country's report count has no row of its own to link to")

    def test_a_small_severity_rise_says_so(self):
        what = marks.build([severity("BD", 7.0, 6.9)], GEN)[0]["what"]
        self.assertIn("(up 0.1, ACAPS trend stable)", what)

    def test_a_price_rise_is_marked_and_a_held_back_jump_is_not(self):
        def food(change):
            return {"lane": "foodprices", "key": "fp:MR", "country": "MR", "url": "https://data.humdata.org/x",
                    "source": {"updated": "2026-12-27T10:04:30"},
                    "food_prices": {"month": "2026-11", "prior_month": "2026-10", "change": change, "series": 14}}
        self.assertIn("median of 20% in November 2026.", marks.build([food(0.2)], GEN)[0]["what"])
        jump = food(9.0)
        jump["food_prices"] = foodprices.hold(jump["food_prices"])
        self.assertEqual(marks.build([jump], GEN), [])

    def test_reading_names_countries_and_leaves_out_old_notices(self):
        got = marks.reading(marks.build([who("2026-04-10", IT=0), who("2026-12-20", CN=0), who("2026-12-18", DE=0),
                                         severity("BD", 7.0, 6.9)], GEN), GEN)
        text = " ".join(r["text"] for r in got)
        self.assertIn("named China and Germany for the first time in two years", text)
        self.assertNotIn("Italy", text)
        self.assertIn("past year's highest in Bangladesh", text)
        self.assertIn("No country has more new IFRC emergencies than usual.", text)

    def test_reading_counts_the_countries_it_does_not_name(self):
        notices = [who(f"2026-12-{d}", **{cc: 0}) for d, cc in zip(range(10, 18), ("CN", "DE", "SY", "CH", "QA", "FR", "KE", "NG"))]
        text = marks.reading(marks.build(notices, GEN), GEN)[1]["text"]
        self.assertIn("Nigeria, Kenya, France, Qatar, Switzerland and 3 more countries for", text)

    def test_nothing_marked(self):
        self.assertEqual(marks.build([who("2026-12-21", CD=19)], GEN), [])
        self.assertEqual(len(marks.reading([], GEN)), 1)


if __name__ == "__main__":
    unittest.main()
