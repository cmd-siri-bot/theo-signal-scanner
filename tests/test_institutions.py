import tempfile
import unittest
from pathlib import Path

from scanner.http_cache import FetchError
from scanner.institutions import normalize, pick_match, read_targets, resolve, write_targets


def org(ror, *names, country="US", chosen=False, parents=(), status="active"):
    return {"chosen": chosen, "organization": {
        "id": f"https://ror.org/{ror}", "status": status,
        "names": [{"value": n, "types": ["ror_display"] if i == 0 else ["alias"]} for i, n in enumerate(names)],
        "locations": [{"geonames_details": {"country_code": country}}],
        "relationships": [{"type": "parent", "id": f"https://ror.org/{p}"} for p in parents]}}


class FakeClient:
    """Answers ROR lookups by name; OpenAlex knows every ROR ID except `missing`."""

    def __init__(self, ror, missing=()):
        self.ror, self.missing = ror, missing

    def get_json(self, url, params=None):
        if "ror.org" in url:
            return {"items": self.ror[params["affiliation"]]}
        ror = url.rsplit("ror:", 1)[1]
        if ror in self.missing:
            raise FetchError("not found", 404)
        return {"id": f"https://openalex.org/I{ror}", "ror": f"https://ror.org/{ror}"}


def target(name, country="US", parent=""):
    return {"institution": name, "country": country, "ror_id": "", "parent_institution": parent,
            "parent_ror_id": "", "notes": "keep me"}


class PickMatchTest(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(normalize("University of California, Los Angeles"), "university of california los angeles")
        self.assertEqual(normalize("Université de Montréal"), "universite de montreal")

    def test_country_separates_institutes_with_the_same_name(self):
        items = [org("de1", "Institute for Advanced Study", country="DE"), org("us1", "Institute for Advanced Study")]
        match = pick_match(items, "Institute for Advanced Study", "US")
        self.assertEqual((match.ror_id, match.confidence), ("https://ror.org/us1", "high"))

    def test_campus_wins_over_the_system(self):
        items = [org("sys", "University of California System", chosen=True),
                 org("ucla", "University of California, Los Angeles")]
        self.assertEqual(pick_match(items, "University of California Los Angeles", "US").ror_id, "https://ror.org/ucla")

    def test_inexact_choice_is_only_medium(self):
        self.assertEqual(pick_match([org("a", "Alpha Lab", chosen=True)], "Alpha", "US").confidence, "medium")

    def test_no_guess_when_unclear(self):
        twins = [org("a", "Alpha"), org("b", "Alpha")]
        for items in ([], twins, [org("a", "Alpha Lab")], [org("a", "Alpha", status="inactive")],
                      [org("a", "Alpha", country="CA", chosen=True)]):
            match = pick_match(items, "Alpha", "US")
            self.assertEqual((match.ror_id, match.confidence), ("", "none"))
            self.assertTrue(match.note)


class ResolveTest(unittest.TestCase):
    def test_lookup_uses_the_institute_and_adds_its_parent(self):
        client = FakeClient({
            "Centre de recherches mathématiques": [org("crm", "Centre de recherches mathématiques", country="CA", parents=["udem"])],
            "Université de Montréal": [org("udem", "Université de Montréal", country="CA")]})
        row = resolve(client, target("Université de Montréal (CRM)", "CA"))
        self.assertEqual((row["openalex_id"], row["parent_openalex_id"]), ("Icrm", "Iudem"))
        self.assertEqual(row["parent_institution"], "Université de Montréal")
        self.assertEqual(row["score_on"], "parent")
        self.assertEqual((row["match_confidence"], row["match_notes"], row["notes"]), ("high", "", "keep me"))

    def test_institute_without_ror_is_left_blank_with_a_reason(self):
        row = resolve(FakeClient({"Brown University": [org("brown", "Brown University")]}),
                      target("ICERM", parent="Brown University"))
        self.assertEqual((row["ror_id"], row["openalex_id"], row["parent_openalex_id"]), ("", "", "Ibrown"))
        self.assertIn("ICERM, Brown University", row["affiliation_search"])
        self.assertIn("No ROR record", row["match_notes"])
        self.assertEqual((row["match_confidence"], row["score_on"]), ("medium", "own"))

    def test_gaps_are_noted(self):
        client = FakeClient({"Alpha": [org("a", "Alpha")], "Beta": [org("b", "Beta")]}, missing=["a"])
        notes = resolve(client, target("Alpha (nickname)", parent="Beta"))["match_notes"]
        self.assertIn("Not in OpenAlex", notes)
        self.assertIn("ROR does not list this parent", notes)

    def test_confirmed_rows_are_not_touched(self):
        row = {**target("Alpha"), "ror_id": "mine", "match_confidence": "confirmed"}
        self.assertEqual(resolve(FakeClient({}), row), row)

    def test_csv_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "t.csv"
            write_targets([target("Université, Montréal")], path)
            row = read_targets(path)[0]
            self.assertEqual((row["institution"], row["match_notes"]), ("Université, Montréal", ""))


if __name__ == "__main__":
    unittest.main()
