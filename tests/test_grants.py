import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from scanner.config import Windows
from scanner.grants import (NSERC_COLUMNS, NSF_NAMES, TITLE_NAMES, coverage, fetch_awards, is_relevant,
                            nsf_triggers, read_nserc)
from scanner.http_cache import FetchError
from scanner.institutions import read_targets

WINDOWS = Windows(date(2026, 12, 15))
IPAM = {"institution": "IPAM", "country": "US"}
UCLA = "University of California-Los Angeles"


def award(number, day="01/15/2026", title="Knots", division="MMS", pec="126700", awardee=UCLA, program="TOPOLOGY"):
    return {"id": str(number), "date": day, "title": title, "divAbbr": division, "managingPec": pec,
            "awardeeName": awardee, "fundProgramName": program, "pdPIName": "Ann  Bee",
            "estimatedTotalAmt": "1200000", "startDate": "09/01/2026", "expDate": "08/31/2029"}


class FakeNSF:
    """Filters by date like NSF, and returns at most one page."""

    def __init__(self, awards, lose=0):
        self.awards, self.lose, self.calls = awards, lose, 0

    def get_json(self, url, params):
        self.calls += 1
        def day(text):
            return datetime.strptime(text, "%m/%d/%Y")
        found = [a for a in self.awards if day(params["dateStart"]) <= day(a["date"]) <= day(params["dateEnd"])]
        return {"response": {"award": found[:params["rpp"] - self.lose] if self.lose else found[:params["rpp"]],
                             "metadata": {"totalCount": len(found)}}}


class FetchTest(unittest.TestCase):
    def test_long_lists_are_split_by_date_without_losses(self):
        awards = [award(i, f"{i % 12 + 1:02}/{i % 28 + 1:02}/2026") for i in range(250)]
        client = FakeNSF(awards)
        found = fetch_awards(client, UCLA, date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual(len({a["id"] for a in found}), 250)
        self.assertGreater(client.calls, 1)

    def test_missing_awards_stop_the_run(self):
        with self.assertRaisesRegex(FetchError, "reported 100"):
            fetch_awards(FakeNSF([award(i) for i in range(100)], lose=1), UCLA, date(2026, 1, 1), date(2026, 12, 31))

    def test_other_awardees_are_dropped(self):
        found = fetch_awards(FakeNSF([award(1), award(2, awardee="Some Other University")]), UCLA,
                             date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual([a["id"] for a in found], ["1"])


class TriggerTest(unittest.TestCase):
    def test_relevant_programs(self):
        self.assertTrue(is_relevant(award(1, division="DMS")))
        self.assertTrue(is_relevant(award(1, division="PHY", pec="128600", program="Particle Phy & Cosmology-Theor")))
        self.assertFalse(is_relevant(award(1, division="PHY", pec="124100", program="AMO Experiment")))
        self.assertFalse(is_relevant(award(1, division="GCP", program="Marine Geology")))

    def test_trigger_fields(self):
        first = {**award(1, "12/01/2026", "Institute for Pure and Applied Mathematics"),
                 "coPDPI": ["Cy  Dee [removed]", "Di Eff", "Gi Ha [removed] (Former)"]}
        awards = [first, award(2, "10/15/2026"),
                  award(3, title="AIMing: Proof"), award(4, division="GCP")]
        triggers, skipped = nsf_triggers(FakeNSF(awards), IPAM, WINDOWS)
        own, parent, aiming = triggers
        self.assertEqual((own["scope"], parent["scope"]), ("own", "parent"))
        self.assertIn(UCLA, parent["notes"])
        self.assertEqual((own["why_now"], parent["why_now"]), (True, False))  # 14 days and 61 days ago
        self.assertEqual([t["ai_for_math"] for t in triggers], [False, False, True])
        self.assertEqual((own["date"], own["start_date"], own["end_date"]), ("2026-12-01", "2026-09-01", "2029-08-31"))
        self.assertEqual(parent["summary"], "$1.2M award to Ann Bee: Knots")
        self.assertTrue(own["source_url"].endswith("AWD_ID=1"))
        self.assertEqual((own["co_investigators"], parent["co_investigators"]), ("Cy Dee; Di Eff", ""))
        self.assertEqual(skipped, 1)

    def test_names_match_the_target_list(self):
        names = {t["institution"] for t in read_targets()}
        self.assertLessEqual(set(NSF_NAMES) | set(TITLE_NAMES), names)


class NsercTest(unittest.TestCase):
    def read(self, *rows):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "nserc.csv"
            path.write_text("\n".join([",".join(NSERC_COLUMNS), *rows]) + "\n", encoding="utf-8")
            return read_nserc({"McGill University"}, WINDOWS, path)

    def test_missing_file_is_created_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "nserc.csv"
            self.assertEqual(read_nserc(set(), WINDOWS, path), [])
            self.assertEqual(path.read_text(encoding="utf-8").strip(), ",".join(NSERC_COLUMNS))

    def test_rows_become_triggers_and_old_ones_are_skipped(self):
        triggers = self.read('McGill University,2026-04-01,Bo Cee,Graphs,"$45,000",Discovery,,,https://example.org,',
                             "McGill University,2020-04-01,Bo Cee,Old,1,Discovery,,,https://example.org,", ",,,,,,,,,")
        self.assertEqual([t["summary"] for t in triggers], ["C$45K award to Bo Cee: Graphs"])

    def test_mistakes_are_explained(self):
        for row, message in [("McGil,2026-04-01,,T,1,,,,u,", "targets.csv"), ("McGill University,April,,T,1,,,,u,", "YYYY"),
                             ("McGill University,2026-04-01,,T,1,,,,,", "source_url")]:
            with self.assertRaisesRegex(ValueError, message):
                self.read(row)

    def test_no_data_is_not_reported_as_zero(self):
        self.assertIn("not filled in", coverage({"institution": "McGill University", "country": "CA"}, []))
        self.assertIn("no NSF awards", coverage({"institution": "Flatiron Institute", "country": "US"}, []))
        self.assertEqual(coverage(IPAM, []), "NSF")


if __name__ == "__main__":
    unittest.main()
