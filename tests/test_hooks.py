import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

from scanner.config import Settings
from scanner.hooks import SERVICE, build_request, check_answer, run, sample
from scanner.http_cache import BudgetExceeded, CostLog, FetchError

GOOD = {"heavy_calc": 2, "heavy_calc_reason": "It says so.", "mentions_ai_or_formal": False,
        "hook": "Computes a\n thing.", "theo_fit": "verification", "theo_fit_reason": "It has proofs."}
SETTINGS = Settings(anthropic_api_key="secret", claude_model="claude-sonnet-5-5")


def paper(arxiv_id="2612.00001", category="hep-th"):
    return {"arxiv_id": arxiv_id, "url": "https://arxiv.org/abs/" + arxiv_id, "title": "On Knots",
            "abstract": "We compute.", "comments": "5 pages", "categories": [category],
            "scored_category": category, "authors": ["Ann Bee"], "people": [{"name": "Ann Bee"}]}


def reply(answer=GOOD, stop="end_turn"):
    text = answer if isinstance(answer, str) else json.dumps(answer)
    return NS(stop_reason=stop, usage=NS(input_tokens=1000, output_tokens=100),
              content=[NS(type="thinking", thinking=""), NS(type="text", text=text)])


class FakeApi:
    def __init__(self, *replies):
        self.replies, self.requests, self.messages = list(replies), [], self

    def create(self, **request):
        self.requests.append(request)
        return self.replies.pop(0)


class HooksTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cache = Path(folder.name)
        self.log = CostLog(self.cache / "_usage.json")

    def go(self, api, papers=None, limit=10, settings=SETTINGS):
        return run(settings, self.log, papers or [paper()], limit, self.cache, api)

    def test_good_answer_needs_review_and_is_not_paid_for_twice(self):
        api = FakeApi(reply())
        first = self.go(api)
        self.assertEqual(first, self.go(api))
        self.assertEqual(len(api.requests), 1)
        self.assertEqual(first[0]["hook"], "Computes a thing.")
        self.assertIs(first[0]["needs_review"], True)
        self.assertAlmostEqual(self.log.usd[SERVICE], 0.003)
        self.assertEqual(self.log.hits[SERVICE], 1)

    def test_author_names_are_not_sent(self):
        self.assertNotIn("Ann Bee", json.dumps(build_request(paper(), "m")))

    def test_invalid_answer_is_retried_once(self):
        row = self.go(FakeApi(reply("not json"), reply()))[0]
        self.assertEqual(row["heavy_calc"], 2)
        self.assertAlmostEqual(row["usd"], 0.006)

    def test_two_bad_answers_leave_blanks_and_a_note_and_are_not_saved(self):
        row = self.go(FakeApi(reply("not json"), reply(stop="max_tokens")))[0]
        self.assertIsNone(row["hook"])
        self.assertIn("cut short", row["notes"])
        self.assertIs(row["needs_review"], True)
        self.assertEqual(self.go(FakeApi(reply()))[0]["theo_fit"], "verification")

    def test_refusal_is_not_retried(self):
        api = FakeApi(reply("", stop="refusal"))
        self.assertIn("declined", self.go(api)[0]["notes"])
        self.assertEqual(len(api.requests), 1)

    def test_check_answer_rejects_bad_fields(self):
        for change in ({"heavy_calc": 4}, {"heavy_calc": True}, {"hook": " "}, {"hook": "A {b."}, {"theo_fit": "other"},
                       {"mentions_ai_or_formal": "no"}, {"extra": 1}):
            with self.subTest(change), self.assertRaises(ValueError):
                check_answer(json.dumps({**GOOD, **change}))

    def test_one_extra_closing_brace_is_removed(self):
        for text, want in (("Done.}", "Done."), ("Uses x^{2}", "Uses x^{2}")):
            self.assertEqual(check_answer(json.dumps({**GOOD, "theo_fit_reason": text}))["theo_fit_reason"], want)

    def test_limit_is_never_passed_and_covers_each_category(self):
        papers = [paper(f"2612.0000{i}", "quant-ph") for i in range(5)] + [paper("2612.00009", "math.CO")]
        self.assertEqual([p["scored_category"] for p in sample(papers, 3)], ["math.CO", "quant-ph", "quant-ph"])
        self.assertEqual(len(sample(papers, None)), 6)
        api = FakeApi()
        self.assertEqual(self.go(api, papers, limit=0), [])
        self.assertEqual(api.requests, [])

    def test_missing_key_or_price_stops_before_any_call(self):
        with self.assertRaises(FetchError):
            self.go(None, settings=Settings(claude_model="claude-sonnet-5-5"))
        with self.assertRaises(ValueError):
            self.go(FakeApi(), settings=Settings(anthropic_api_key="x", claude_model="unknown"))

    def test_spending_stop_prevents_another_call(self):
        self.log.add_call(SERVICE, 10.0)
        api = FakeApi(reply())
        with self.assertRaises(BudgetExceeded):
            self.go(api)
        self.assertEqual(api.requests, [])

    def test_many_papers_run_in_parallel_and_stay_in_order(self):
        papers = [{**paper(f"2612.{i:05}"), "title": f"Paper {i}"} for i in range(50)]
        rows = self.go(FakeApi(*[reply()] * 50), papers, limit=None)
        self.assertEqual([r["arxiv_id"] for r in rows], [p["arxiv_id"] for p in papers])
        self.assertEqual(self.log.calls[SERVICE], 50)
        self.assertAlmostEqual(self.log.usd[SERVICE], 0.15)


if __name__ == "__main__":
    unittest.main()
