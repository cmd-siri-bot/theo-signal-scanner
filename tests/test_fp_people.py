import unittest

from scanner.fp_people import coauthors, identify, is_firstprinciples, target_routes, unlisted_staff

PHYSICS, MEDICINE = "31", "27"


def profile(author_id, name, place="Uni", years=(2026,), orcid=None, field=PHYSICS):
    return {"id": f"https://openalex.org/{author_id}", "display_name": name, "orcid": orcid, "works_count": 5,
            "affiliations": [{"institution": {"id": place, "display_name": place}, "years": list(years)}],
            "topics": [{"field": {"id": f"https://openalex.org/fields/{field}"}}]}


def person(name="Ann Bee", confidence="", ids=""):
    return {"name": name, "openalex_author_id": ids, "confidence": confidence, "notes": "mine"}


def work(title, *authors, field=PHYSICS, date="2026-01-01"):
    return {"id": "https://openalex.org/" + title, "doi": None, "title": title, "publication_date": date,
            "primary_topic": {"field": {"id": f"https://openalex.org/fields/{field}"}},
            "authorships": [{"author": {"id": f"https://openalex.org/{i}", "display_name": n},
                             "raw_author_name": n, "raw_affiliation_strings": []} for i, n in authors]}


class WorksClient:
    def __init__(self, works=None, authors=()):
        self.works, self.authors = works or {}, list(authors)

    def get_json(self, url, params):
        results = self.authors if url.endswith("authors") else self.works[params["filter"].split(":")[1]]
        return {"results": results, "meta": {"count": len(results)}}


STAFF = [{"name": "Bee, Ann", "author_id": "A1", "title": "Paper"}]


class IdentifyTest(unittest.TestCase):
    def test_company_name_is_not_confused_with_the_phrase(self):
        for text in ["FirstPrinciples Inc", "First Principles , Toronto , Ontario", "FirstPrinciples Foundation"]:
            self.assertTrue(is_firstprinciples(text), text)
        for text in ["Molecular Simulations from First Principles e.V", "First Principles, King City, Ontario"]:
            self.assertFalse(is_firstprinciples(text), text)

    def test_high_needs_an_affiliation_or_a_shared_orcid(self):
        row = identify(person(), [profile("A1", "Ann Bee", orcid="x"), profile("A2", "Ann Bee", "Other", orcid="x"),
                                  profile("A3", "Ann Bee", "Uni"), profile("A4", "Ann Bee", "Elsewhere"),
                                  profile("A5", "Ann Bee", "Uni", field=MEDICINE)], STAFF)
        self.assertEqual((row["confidence"], row["openalex_author_id"]), ("high", "A1|A2"))
        self.assertIn("A3", row["to_confirm"])
        self.assertNotIn("A4", row["to_confirm"])
        self.assertNotIn("A5", row["to_confirm"])
        self.assertEqual(row["notes"], "mine")

    def test_missing_orcids_do_not_link_profiles(self):
        row = identify(person(), [profile("A1", "Ann Bee"), profile("A2", "Ann Bee", "Other")], STAFF)
        self.assertEqual(row["openalex_author_id"], "A1")

    def test_name_alone_is_never_high(self):
        one = identify(person(), [profile("A9", "Ann Bee"), profile("A8", "Ann Other")], [])
        two = identify(person(), [profile("A8", "Ann Bee"), profile("A9", "Ann Bee")], [])
        self.assertEqual([r["confidence"] for r in (one, two)], ["medium", "low"])
        self.assertEqual([r["openalex_author_id"] for r in (one, two)], ["", ""])

    def test_confirmed_rows_are_not_touched(self):
        for confidence in ("confirmed", "contact only"):
            row = person(confidence=confidence, ids="A7")
            self.assertEqual(identify(row, [], STAFF), row)

    def test_contact_only_gives_no_routes(self):
        people = [person(confidence="contact only", ids="A1")]
        self.assertEqual(coauthors(WorksClient({"A1": [work("W", ("A1", "Ann Bee"), ("B1", "Bo"))]}), people), {})

    def test_unlisted_staff(self):
        staff = STAFF + [{"name": n, "author_id": "A2", "title": "Paper"}
                         for n in ("Person, New", "New Person", "Person, New")]
        self.assertEqual(unlisted_staff([person()], staff), ["New Person"])


class CoauthorsTest(unittest.TestCase):
    def test_only_trusted_people_give_routes(self):
        people = [person(confidence="high", ids="A1"), person("Cy Dee", "medium", "A2")]
        found = coauthors(WorksClient({"A1": [work("W", ("A1", "Ann Bee"), ("B1", "Bo"), ("A6", "Cy Dee"))]}), people)
        self.assertEqual(list(found), ["B1"])  # A2 was never fetched, and colleagues are left out
        self.assertEqual(found["B1"]["papers"][0]["fp_person"], "Ann Bee")

    def test_large_collaborations_are_skipped(self):
        crowd = [(f"B{i}", f"Person {i}") for i in range(15)]
        works = {"A1": [work("Big", ("A1", "Ann Bee"), *crowd)]}
        self.assertEqual(coauthors(WorksClient(works), [person(confidence="high", ids="A1")]), {})

    def test_mixed_profile_keeps_only_relevant_fields(self):
        mixed = "A5005344298"
        works = {mixed: [work("Trees", (mixed, "X"), ("B1", "Bo"), field="23"), work("Holes", (mixed, "X"), ("B2", "Di"))]}
        self.assertEqual(list(coauthors(WorksClient(works), [person(confidence="high", ids=mixed)])), ["B2"])

    def test_routes_need_a_target_institution(self):
        def author(i, *lineage):
            return {"id": f"https://openalex.org/{i}", "display_name": i, "last_known_institutions": [
                {"lineage": [f"https://openalex.org/{x}" for x in lineage]}]}
        targets = [{"institution": "Institute", "openalex_id": "I1", "parent_openalex_id": "I2"}]
        shared = {i: {"name": i, "papers": []} for i in ("B1", "B2", "B3")}
        client = WorksClient(authors=[author("B1", "I1"), author("B2", "I2"), author("B3", "I9")])
        self.assertEqual([r["name"] for r in target_routes(client, shared, targets)], ["B1", "B2"])


if __name__ == "__main__":
    unittest.main()
