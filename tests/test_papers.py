import unittest
from datetime import date, timedelta

from scanner.config import Windows
from scanner.http_cache import FetchError
from unittest import mock

from scanner import papers as papers_module
from scanner.papers import add_older, choose_window, match_by_doi, match_by_title, parse_feed, people_at_targets, pull_arxiv, run

OA = "https://openalex.org/"
DAY = date(2026, 12, 15)


def entry(arxiv_id, day="2026-12-10", authors=("Ann Bee",), title="On  Knots", primary="math.CO", extra=()):
    people = "".join(f"<author><name>{a}</name></author>" for a in authors)
    cats = "".join(f'<category term="{c}"/>' for c in (primary, *extra))
    return (f"<entry><id>http://arxiv.org/abs/{arxiv_id}v2</id><published>{day}T10:00:00Z</published>"
            f"<title>{title}</title><summary>An\n abstract.</summary>{people}{cats}"
            f'<arxiv:primary_category term="{primary}"/></entry>')


def feed(total, *entries):
    return ('<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom" '
            'xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">'
            f"<opensearch:totalResults>{total}</opensearch:totalResults>{''.join(entries)}</feed>")


def work(doi_id, *authors, title="On Knots"):
    """Each author is (name, institution ID or None)."""
    return {"id": OA + "W1", "doi": f"https://doi.org/10.48550/arxiv.{doi_id}", "title": title, "primary_topic": None, "ids": {},
            "authorships": [{"author": {"id": OA + "A1", "display_name": n}, "raw_author_name": n,
                             "raw_affiliation_strings": [],
                             "institutions": [{"id": OA + i, "lineage": [OA + i]}] if i else []} for n, i in authors]}


TARGET = {"institution": "Inst", "openalex_id": "I1", "parent_openalex_id": "I2", "affiliation_search": "",
          "score_on": "own"}


class FakeClient:
    def __init__(self, feeds=(), works=(), by_title=()):
        self.feeds, self.works, self.by_title, self.forgotten = list(feeds), works, by_title, 0

    def get_text(self, url, params):
        return self.feeds.pop(0)

    def forget(self, url, params):
        self.forgotten += 1

    def get_json(self, url, params):
        return {"results": list(self.works if params["filter"].startswith("doi:") else self.by_title)}


class ArxivTest(unittest.TestCase):
    def test_parse_feed(self):
        total, papers = parse_feed(feed(9, entry("2612.00001", primary="cs.IT", extra=("math.CO",)), entry("math/0601001")))
        self.assertEqual(total, 9)
        self.assertEqual([p["arxiv_id"] for p in papers], ["2612.00001", "math/0601001"])
        self.assertEqual((papers[0]["title"], papers[0]["abstract"]), ("On Knots", "An abstract."))
        self.assertEqual((papers[0]["primary_category"], papers[0]["scored_category"]), ("cs.IT", "math.CO"))

    def test_mistaken_empty_page_is_retried(self):
        client = FakeClient([feed(1), feed(1, entry("2612.00001"))])
        self.assertEqual(len(pull_arxiv(client, DAY, DAY)), 1)
        self.assertEqual(client.forgotten, 1)
        with self.assertRaises(FetchError):
            pull_arxiv(FakeClient([feed(1)] * 3), DAY, DAY)

    def test_no_results_is_not_an_error(self):
        self.assertEqual(pull_arxiv(FakeClient([feed(0)]), DAY, DAY), [])


class WindowTest(unittest.TestCase):
    def rates(self, *found):
        """Match counts out of 10, newest day first."""
        return {DAY - timedelta(days=i): (n, 10) for i, n in enumerate(found)}

    def test_window_ends_on_the_latest_well_covered_day(self):
        self.assertEqual(choose_window(self.rates(0, 2, 8, 9, 10), DAY), (date(2026, 12, 6), date(2026, 12, 12)))

    def test_window_never_ends_more_than_a_week_back(self):
        self.assertEqual(choose_window(self.rates(*[0] * 14), DAY)[1], date(2026, 12, 8))


class MatchTest(unittest.TestCase):
    def test_title_match_needs_a_shared_author(self):
        for author, expected in (("Bee, Ann", "exact title"), ("Someone Else", "")):
            paper = {"title": "On Knots!", "authors": ["Ann Bee"], "work": None, "match_method": ""}
            match_by_title(FakeClient(by_title=[work("x", (author, "I1"))]), paper)
            self.assertEqual(paper["match_method"], expected)

    def test_published_paper_is_matched_by_its_arxiv_id(self):
        published = {**work("x", ("Ann", "I1")), "doi": "https://doi.org/10.1103/abc",
                     "ids": {"arxiv": "https://arxiv.org/abs/2612.00001"}}
        unrelated = {**work("x", ("Ann", "I1")), "doi": None}
        papers = [{"arxiv_id": "2612.00001"}, {"arxiv_id": "2612.00002"}]
        match_by_doi(FakeClient(works=[published, unrelated]), papers)
        self.assertEqual([p["work"] for p in papers], [published, None])

    def test_parent_only_authors_count_when_the_parent_is_scored(self):
        paper = {"work": work("x", ("Ann", "I1"), ("Bo", "I2"), ("Cy", "I3"))}
        self.assertEqual([p["name"] for p in people_at_targets(paper, [TARGET])], ["Ann"])
        people = people_at_targets(paper, [{**TARGET, "score_on": "parent"}])
        self.assertEqual([p["name"] for p in people], ["Ann", "Bo"])

    def test_run_accounts_for_every_paper(self):
        day = "2026-12-15"
        crowd = [f"Person {i}" for i in range(16)]
        entries = [entry(f"2612.0000{i}", day) for i in range(1, 5)] + [entry("2612.00005", day, crowd)]
        entries += [entry(f"2612.0001{i}", day) for i in range(10)]
        works = [work("2612.00001", ("Ann", "I1")), work("2612.00002", ("Ann", None)), work("2612.00003", ("Ann", "I3")),
                 work("2612.00005", ("Ann", "I1"))] + [work(f"2612.0001{i}", ("Ann", "I1")) for i in range(10)]
        result = run(FakeClient([feed(15, *entries)], works), [TARGET], Windows(DAY))
        counts = result["counts"]
        self.assertEqual(list(counts.values()), [15, 1, 1, 1, 1, 11])
        self.assertEqual(counts["submitted in the window"], sum(list(counts.values())[1:]))


class AddOlderTest(unittest.TestCase):
    def go(self, wanted):
        weeks = []

        def pull(client, start, end):
            weeks.append((start, end))
            return [{"arxiv_id": str(len(weeks))}]

        recent = {"papers": [{"arxiv_id": "0"}], "start": date(2026, 12, 4)}
        with mock.patch.object(papers_module, "pull_arxiv", pull), \
                mock.patch.object(papers_module, "match_by_doi"), mock.patch("builtins.print"), \
                mock.patch.object(papers_module, "keep_target_papers",
                                  lambda c, p, t: (p, {"submitted in the window": 1})):
            return add_older(None, [], recent, wanted), weeks

    def test_goes_back_week_by_week_without_gaps_or_overlap(self):
        (found, start), weeks = self.go(3)
        self.assertEqual(weeks, [(date(2026, 11, 27), date(2026, 12, 3)), (date(2026, 11, 20), date(2026, 11, 26))])
        self.assertEqual((len(found), start), (3, date(2026, 11, 20)))

    def test_does_nothing_when_there_are_enough(self):
        self.assertEqual(self.go(1)[1], [])


if __name__ == "__main__":
    unittest.main()
