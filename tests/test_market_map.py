import unittest
from datetime import date

from scanner.config import Windows
from scanner.market_map import ALL_SUBFIELDS, abstract_text, ai_interest, count_rows, map_target, tag_works
from scanner.openalex import fetch_all

OA = "https://openalex.org/"


def author(author_id, *units, text=""):
    """Each unit is (institution ID, *lineage IDs)."""
    return {"author": {"id": OA + author_id}, "raw_author_name": author_id, "raw_affiliation_strings": [text],
            "institutions": [{"id": OA + u[0], "lineage": [OA + i for i in u]} for u in units]}


def work(title, *authors, subfield="3106", topic="T1", abstract=None):
    return {"id": OA + "W" + title, "doi": None, "title": title, "publication_date": "2026-01-01",
            "primary_topic": {"id": OA + topic, "subfield": {"id": OA + "subfields/" + subfield}},
            "authorships": list(authors), "abstract_inverted_index": abstract}


def total(papers):
    return next(r for r in count_rows(papers) if r["subfield"] == ALL_SUBFIELDS)


class CountTest(unittest.TestCase):
    def test_counts_distinct_authors_at_the_institution_only(self):
        papers = tag_works([work("One", author("A1", ("I1",)), author("A2", ("I9",))),
                            work("Two", author("A1", ("I1",)), author("A3", ("I2", "I1")), subfield="2610")], "I1")
        self.assertEqual((total(papers)["active_authors"], total(papers)["works"]), (2, 2))
        by_name = {r["subfield"]: r["active_authors"] for r in count_rows(papers)}
        self.assertEqual((by_name["Nuclear and High Energy Physics"], by_name["Mathematical Physics"]), (1, 2))

    def test_large_collaborations_only_count_in_all_sizes(self):
        crowd = [author(f"A{i}", ("I1",)) for i in range(16)]
        row = total(tag_works([work("Big", *crowd), work("Small", author("A0", ("I1",)))], "I1"))
        self.assertEqual((row["active_authors"], row["works"]), (1, 1))
        self.assertEqual((row["active_authors_all_sizes"], row["works_all_sizes"]), (16, 2))

    def test_preprint_and_journal_version_count_once(self):
        papers = tag_works([work("On Knots", author("A1", ("I1",))), work("On knots.", author("A2", ("I1",)))], "I1")
        self.assertEqual((total(papers)["works"], total(papers)["active_authors"]), (1, 2))

    def test_excluded_unit_is_skipped_unless_author_is_also_at_the_institution(self):
        lab = ("LAB", "I1")
        papers = tag_works([work("W", author("A1", lab), author("A2", lab, ("I1",)))], "I1", excluded={"LAB"})
        self.assertEqual(list(papers[0]["authors"]), ["A2"])

    def test_affiliation_text_must_match_and_be_at_the_parent(self):
        text = "ICERM, Brown University, Providence"
        papers = tag_works([work("W", author("A1", ("I1",), text=text), author("A2", ("I1",), text="Brown University"),
                                 author("A3", ("I9",), text=text))], "I1", terms=["ICERM, Brown University"])
        self.assertEqual(list(papers[0]["authors"]), ["A1"])

    def test_quantum_information_is_a_subset_row(self):
        papers = tag_works([work("Q", author("A1", ("I1",)), subfield="3107", topic="T10020")], "I1")
        self.assertEqual(count_rows(papers)[-1]["works"], 1)
        self.assertEqual(total(papers)["works"], 1)

    def test_ai_share_ignores_missing_abstracts_and_flags_small_samples(self):
        one = author("A1", ("I1",))
        works = [work("a", one, abstract={"machine": [0], "learning": [1]}), work("b", one, abstract={"knots": [0]}),
                 work("c", one)]
        self.assertEqual(abstract_text(works[0]), "machine learning")
        result = ai_interest(tag_works(works, "I1"))
        self.assertEqual((result["ai_works"], result["abstracts"], result["ai_share"]), (1, 2, 0.5))
        self.assertTrue(result["small_sample"])


class PagesClient:
    def __init__(self, *pages):
        self.pages, self.asked = list(pages), []

    def get_json(self, url, params):
        self.asked.append(params)
        results = self.pages.pop(0) if self.pages else []
        return {"results": results, "meta": {"next_cursor": "next" if self.pages else None}}


class FetchTest(unittest.TestCase):
    def test_fetch_all_follows_cursors_and_drops_repeats(self):
        client = PagesClient([{"id": 1}, {"id": 2}], [{"id": 2}, {"id": 3}])
        self.assertEqual([r["id"] for r in fetch_all(client, "f", "id")], [1, 2, 3])
        self.assertEqual([p["cursor"] for p in client.asked], ["*", "next"])

    def test_parent_can_be_the_scored_scope(self):
        target = {"institution": "Uni (Inst)", "openalex_id": "I1", "parent_openalex_id": "I2",
                  "parent_institution": "Uni", "affiliation_search": "", "score_on": "parent"}
        client = PagesClient([], [])
        entries = map_target(client, target, Windows(date(2026, 12, 15)))
        self.assertEqual([(e["scope"], e["scored"]) for e in entries], [("own", False), ("parent", True)])
        self.assertIn("from_publication_date:2025-12-15", client.asked[0]["filter"])


if __name__ == "__main__":
    unittest.main()
