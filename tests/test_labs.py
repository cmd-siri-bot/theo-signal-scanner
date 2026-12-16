import unittest
from datetime import date

from scanner import config, labs, outputs

WINDOWS = config.Windows(date(2026, 12, 15))
LAB = {"lab": "Fermilab", "country": "US", "openalex_id": "I1", "doe_name": "Fermi National Accelerator Laboratory",
       "target_name": "Fermi National Accelerator Laboratory"}
TRIUMF = {"lab": "TRIUMF", "country": "CA", "openalex_id": "I2", "doe_name": "", "target_name": "TRIUMF"}


def paper(ident, category, abstract="", cross=()):
    return {"arxiv_id": ident, "title": "T " + ident, "abstract": abstract, "comments": "", "submitted": "2026-12-01",
            "primary_category": category, "categories": [category, *cross], "url": "https://arxiv.org/abs/" + ident}


def award(number="1", lab="Fermi National Accelerator Laboratory (FNAL)", theme="theory", day="2026-11-01"):
    return {"award_number": number, "lab": lab, "person": "Lu, Yao", "title": "Sensors", "program_office": "HEP",
            "program_area": "", "start_date": day, "end_date": "2028-01-01", "latest_award_date": day,
            "amount_to_date": "750000", "theme": theme, "evidence": ""}


class LabTests(unittest.TestCase):
    def setUp(self):
        self.papers = {"1": paper("1", "hep-ph", "LLM agents compute"), "2": paper("2", "hep-th"),
                       "3": paper("3", "physics.acc-ph", "AI control"), "4": paper("4", "nucl-th", cross=["quant-ph"])}
        self.authors = {"1": [{"id": "A1", "name": "Wang, Isaac"}], "2": [{"id": "A1", "name": "Wang, Isaac"}],
                        "3": [{"id": "A2", "name": "B"}], "4": [{"id": "", "name": "C D"}]}
        self.checked = {"1": {"arxiv_id": "1", "group": "ai", "evidence": "LLM agents compute"}}

    def summary(self, lab=LAB, awards=(), coauthors=None):
        return labs.summarize(lab, self.authors, self.papers, self.checked, coauthors or {}, list(awards))

    def test_arxiv_id_comes_from_locations_then_doi(self):
        place = {"landing_page_url": "http://arxiv.org/abs/hep-ph/0601001v2"}
        self.assertEqual(labs.arxiv_id({"doi": "https://doi.org/10.1/x", "locations": [place]}), "hep-ph/0601001")
        self.assertEqual(labs.arxiv_id({"doi": "https://doi.org/10.48550/arXiv.2612.00001", "locations": []}), "2612.00001")
        self.assertEqual(labs.arxiv_id({"doi": None, "locations": None}), "")

    def test_only_theory_is_counted_and_the_main_scan_gap_is_shown(self):
        found = self.summary()
        self.assertEqual((found["papers"], found["theory_papers"], found["theory_people"]), (4, 3, 2))
        self.assertEqual(found["read_by_main_scan"], 2)
        self.assertEqual(found["ai_papers"], ["1"])

    def test_unread_lists_theory_papers_that_mention_ai(self):
        self.assertEqual(labs.unread(self.papers, self.checked), [])
        self.assertEqual([p["arxiv_id"] for p in labs.unread(self.papers, {})], ["1"])

    def test_triggers_need_a_theme_a_target_and_a_date_in_the_window(self):
        awards = [award("1"), award("2", theme=""), award("3", day="2025-01-01"), award("4", lab="Argonne National Laboratory (ANL)")]
        rows = labs.lab_triggers(awards, [LAB, TRIUMF], WINDOWS)
        self.assertEqual([r["notes"].split(";")[0] for r in rows], ["Award 1"])
        self.assertFalse(outputs.feed_rows(rows, [])[0]["counts_in_account_score"])

    def test_tabs_leave_canadian_award_fields_blank(self):
        data = {"labs": [self.summary(TRIUMF), self.summary(awards=[award()])], "papers": self.papers,
                "authors": {"Fermilab": self.authors}, "checked": self.checked, "awards": [award()], "hooks": {}}
        rows = {r["lab"]: r for r in outputs.lab_rows(data, [{"institution": "TRIUMF", "rank": 15}])}
        self.assertIsNone(rows["TRIUMF"]["active_doe_awards"])
        self.assertEqual(rows["Fermilab"]["awards_theory"], 1)
        self.assertEqual(rows["TRIUMF"]["account_rank"], 15)
        leads = outputs.lab_lead_rows(data)
        self.assertEqual([(r["kind"], r["name"], r["lab"]) for r in leads],
                         [("Paper", "Isaac Wang", "Fermilab"), ("Award", "Yao Lu", "Fermilab")])
        self.assertTrue(all(r["needs_review"] for r in leads))

    def test_saved_lists_are_consistent(self):
        targets = {t["institution"] for t in labs.read_csv(config.ROOT / "data" / "targets.csv")}
        for lab in labs.read_csv(labs.LABS_PATH):
            self.assertIn(lab["target_name"], targets | {""})
        for row in labs.read_csv(labs.AI_PATH):
            self.assertIn(row["group"], ("ai", "disclosed", "tests", "other"))
            self.assertEqual(bool(row["evidence"]), row["group"] != "other")
        self.assertLessEqual({a["theme"] for a in labs.read_csv(labs.AWARDS_PATH)}, {"", *labs.THEMES})


if __name__ == "__main__":
    unittest.main()
