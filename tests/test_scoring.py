import csv
import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

from scanner import config, outputs, scoring
from scanner.market_map import ALL_SUBFIELDS


def target(name, country="US", kind="university", notes=""):
    return {"institution": name, "country": country, "type": kind, "notes": notes, "competing_program": ""}


def entry(name, authors, share=0.1, small=False):
    return {"institution": name, "scored": True, "rows": [{"subfield": ALL_SUBFIELDS, "active_authors": authors}],
            "ai": {"ai_share": share, "small_sample": small}}


def grant(institution="A", person="Jesse D Thaler", co="", title="Knots", scope="own", why_now=False):
    return {"institution": institution, "person": person, "co_investigators": co, "title": title, "scope": scope,
            "why_now": why_now}


def paper(number, *people, category="hep-th", heavy=1, ai=False):
    """Each person is (author ID, name, institution)."""
    ident = f"2612.{number:05}"
    return ({"arxiv_id": ident, "title": f"Paper {number}", "url": "https://arxiv.org/abs/" + ident,
             "submitted": "2026-12-01", "scored_category": category,
             "people": [{"author_id": i, "name": n, "institutions": [w]} for i, n, w in people],
             "work": {"authorships": [{"author": {"id": i}, "institutions": [{"display_name": w}, {"display_name": "Home U"}]}
                                      for i, n, w in people]}},
            {"arxiv_id": ident, "heavy_calc": heavy, "heavy_calc_reason": "r", "mentions_ai_or_formal": ai,
             "hook": "Shows.", "theo_fit": "verification", "theo_fit_reason": "r", "notes": ""})


def ranked_people(items, accounts=({"institution": "A", "account_score": 50.0},), triggers=(), coauthors=None, ai_group="ai"):
    people = scoring.gather_people([p for p, _ in items], [h for _, h in items])
    for person in people:
        person.update(role="likely PI", recent_works=2, works_count=40, first_year=2001)
    return scoring.score_people(people, list(accounts), coauthors or {}, list(triggers), [
        {"arxiv_id": p["arxiv_id"], "group": ai_group} for p, h in items if h["mentions_ai_or_formal"] and ai_group])


class AccountTest(unittest.TestCase):
    def score(self, targets, entries, triggers=(), coverage=None, routes=()):
        funding = {"triggers": list(triggers), "coverage": coverage or {t["institution"]: "NSF" for t in targets}}
        return {a["institution"]: a for a in scoring.score_accounts(targets, entries, funding, list(routes))}

    def test_missing_grants_are_blank_and_the_score_is_rescaled(self):
        a = self.score([target("A", "CA", "institute")], [entry("A", 100)], coverage={"A": "none: NSERC"})["A"]
        self.assertIsNone(a["points"]["grants"])
        self.assertEqual((a["raw_points"], a["points_available"], a["account_score"]), (65.0, 80, 81.2))
        self.assertIn("Grants not scored", a["notes"])

    def test_conference_and_parent_grants_are_not_counted(self):
        grants = [grant(), grant(title="Conference: Knots"), grant(scope="parent")]
        self.assertEqual(self.score([target("A")], [entry("A", 10)], grants)["A"]["grants_counted"], 1)

    def test_a_small_sample_neither_scores_nor_sets_the_scale(self):
        found = self.score([target("A"), target("B")], [entry("A", 10, 0.2), entry("B", 2, 0.5, small=True)])
        self.assertEqual(found["A"]["points"]["ai_interest"], 15)
        self.assertIsNone(found["B"]["points"]["ai_interest"])

    def test_points_add_up_and_never_pass_100(self):
        routes = [{"institutions": ["A"]}] * 5
        a = self.score([target("A", "CA", "institute")], [entry("A", 10)], [grant()], routes=routes)["A"]
        self.assertEqual(a["account_score"], 100)
        self.assertAlmostEqual(sum(a["points"].values()), a["raw_points"])


class PeopleTest(unittest.TestCase):
    def test_profiles_join_only_with_the_same_name_and_institution(self):
        people = scoring.gather_people([paper(1, ("I1", "Ann Bee", "A"))[0], paper(2, ("I2", "Ann Bee", "A"))[0],
                                        paper(3, ("I3", "Ann Bee", "B"))[0]], [])
        self.assertEqual([p["author_ids"] for p in people], [["I1", "I2"], ["I3"]])

    def test_best_paper_and_points(self):
        items = [paper(1, ("I1", "Ann Bee", "A"), heavy=3), paper(2, ("I1", "Ann Bee", "A"), heavy=1, ai=True)]
        person = ranked_people(items, coauthors={"I1": {"papers": [{"fp_person": "F", "date": "2025", "title": "", "url": ""}]}})[0]
        self.assertEqual(person["paper"]["arxiv_id"], "2612.00001")
        self.assertEqual(person["points"], {"account": 12.5, "subfield": 15, "heavy_calc": 15, "decision_role": 15,
                                            "warm_route": 15, "uses_ai": 10, "active_lately": 5})
        self.assertEqual(person["person_score"], 87.5)

    def test_co_investigators_match_and_initials_are_ignored(self):
        person = ranked_people([paper(1, ("I1", "Matthew D. Schwartz", "A"))],
                               triggers=[grant(co="Ann Bee; Matthew Schwartz"), grant("B", "Matthew Schwartz")])[0]
        self.assertEqual(len(person["grants"]), 1)

    def test_a_shared_name_matches_no_grant(self):
        items = [paper(1, ("I1", "Jesse A Thaler", "A"), ("I2", "Jesse Thaler", "A"))]
        self.assertEqual([p["grants"] for p in ranked_people(items, triggers=[grant()])], [[], []])

    def test_recent_grant_goes_first_but_a_conference_grant_does_not(self):
        items = [paper(1, ("I1", "Ann Bee", "A"), heavy=3), paper(2, ("I2", "Jesse Thaler", "A"), heavy=0)]
        self.assertEqual(ranked_people(items, triggers=[grant(why_now=True)])[0]["name"], "Jesse Thaler")
        meeting = grant(why_now=True, title="Conference: Knots")
        self.assertEqual(ranked_people(items, triggers=[meeting])[0]["name"], "Ann Bee")

    def test_applied_papers_are_left_out(self):
        for category, want in (("physics.flu-dyn", False), ("cs.CE", False), ("math.CO", True), ("cs.CC", True),
                               ("math-ph", True), ("gr-qc", True)):
            self.assertIs(scoring.on_topic({"arxiv_id": "1", "primary_category": category}), want, category)
        self.assertFalse(scoring.on_topic({"arxiv_id": "2610.12870", "primary_category": "math.AP"}))

    def test_only_ai_that_did_part_of_the_work_earns_points(self):
        items = [paper(1, ("I1", "Ann Bee", "A"), ai=True)]
        for group, points in (("ai", 10), ("lean", 10), ("lean and ai", 10), ("other", 0), ("responds", 0), (None, 0)):
            person = ranked_people(items, ai_group=group)[0]
            self.assertEqual(person["points"]["uses_ai"], points, group)
            self.assertEqual("nobody has checked" in outputs.person_notes(person), group is None)

    def test_universities_have_room_to_expand(self):
        funding = {"triggers": [], "coverage": {"A": "NSF"}}
        for kind in ("university", "institute"):
            account = scoring.score_accounts([target("A", kind=kind)], [entry("A", 30)], funding, [])[0]
            self.assertEqual(account["points"]["room_to_expand"], 10)

    def test_checked_papers_have_known_groups_and_evidence(self):
        rows = scoring.read_ai_papers()
        self.assertEqual(len(rows), len({r["arxiv_id"] for r in rows}))
        self.assertLessEqual({r["group"] for r in rows}, {*scoring.AI_IN_WORK, "responds", "other"})
        self.assertTrue(all(r["evidence"] for r in rows if r["group"] != "other"))

    def test_likely_role(self):
        for year, works, want in ((2016, 30, "likely PI"), (2016, 29, "unclear"), (2017, 99, "likely postdoc"),
                                  (2023, 1, "likely postdoc"), (2024, 5, "unclear"), (None, 0, "unclear")):
            self.assertEqual(scoring.likely_role(year, works, 2026), want, year)

    def test_cards_are_limited_per_account(self):
        items = [paper(i, (f"I{i}", f"Ann B{i}x", "A"), heavy=3) for i in range(6)] + [paper(9, ("I9", "Cy Dee", "B"), heavy=0)]
        ranked = ranked_people(items, [{"institution": "A", "account_score": 50.0}, {"institution": "B", "account_score": 1.0}])
        cards = scoring.choose_cards(ranked)
        self.assertEqual([(p["institution"], p["overall_rank"]) for p in cards], [("A", 1), ("A", 2), ("A", 3), ("A", 4), ("B", 7)])

    def test_discovery_spreads_people_and_skips_the_cards(self):
        items = [paper(i, (f"I{i}", f"Ann B{i}x", "A"), category=c)
                 for i, c in enumerate(["hep-th"] * 5 + ["math.CO", "quant-ph"])]
        ranked = ranked_people(items)
        chosen = scoring.choose_discovery(ranked, ranked[:1], {"A": "US university"}, 3)
        self.assertEqual(len({p["paper"]["scored_category"] for p in chosen}), 3)
        self.assertNotIn(ranked[0], chosen)


class OutputTest(unittest.TestCase):
    def test_ai_points_from_another_paper_are_explained(self):
        items = [paper(1, ("I1", "Ann Bee", "A"), heavy=3), paper(2, ("I1", "Ann Bee", "A"), heavy=1, ai=True)]
        self.assertIn("AI points come from another paper: Paper 2", outputs.person_notes(ranked_people(items)[0]))

    def test_shared_institute_is_explained(self):
        mit = "Massachusetts Institute of Technology (IAIFI)"
        unit = next(iter(config.SHOWN_UNITS[mit].values()))
        person = ranked_people([paper(1, ("I1", "Ann Bee", mit))], [{"institution": mit, "account_score": 50.0}])[0]
        person["places"] = {"The " + unit: None, "Harvard University": None}
        self.assertIn("only through", outputs.person_notes(person))
        self.assertEqual(outputs.seat(person), "Harvard University")
        person["places"]["Massachusetts Institute of Technology"] = None
        self.assertNotIn("only through", outputs.person_notes(person))
        self.assertEqual(outputs.seat(person), mit)

    def test_workbook_and_csv_match_and_formulas_are_not_run(self):
        rows = [{"name": "=1+1", "notes": "é\x07", "source_url": "https://example.org"}]
        with tempfile.TemporaryDirectory() as folder:
            outputs.write_tabs({"tab": (["name", "notes", "source_url"], rows)}, Path(folder))
            sheet = load_workbook(Path(folder) / "scanner_v0.xlsx")["tab"]
            self.assertEqual((sheet["A2"].value, sheet["A2"].data_type, sheet["B2"].value), ("=1+1", "s", "é"))
            self.assertEqual(sheet["C2"].hyperlink.target, "https://example.org")
            with (Path(folder) / "tab.csv").open(encoding="utf-8-sig", newline="") as file:
                self.assertEqual(len(list(csv.DictReader(file))), 1)

    def test_ai_workflow_lists_each_person_on_a_checked_paper(self):
        items = [paper(1, ("I1", "Ann Bee", "A"), ("I2", "Cy Dee", "A")), paper(2, ("I3", "Eve Fox", "A"))]
        ranked = ranked_people(items)
        scoring.choose_cards(ranked)
        rows = outputs.ai_workflow_rows(ranked, [{"arxiv_id": "2612.00001", "group": "lean", "evidence": "q"},
                                                 {"arxiv_id": "9999.00001", "group": "ai", "evidence": "q"}])
        self.assertEqual({r["name"] for r in rows}, {"Ann Bee", "Cy Dee"})
        self.assertTrue(all(r["source_url"] and r["evidence"] for r in rows))

    def test_display_name(self):
        self.assertEqual(outputs.display_name("Mann, Robert B."), "Robert B. Mann")


if __name__ == "__main__":
    unittest.main()
