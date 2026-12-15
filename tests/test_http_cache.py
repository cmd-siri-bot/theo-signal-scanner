import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

import requests

from scanner.config import Settings
from scanner.http_cache import BudgetExceeded, Client, CostLog, FetchError, build_url, scrub

KEY = "secret-key"
OA = "https://api.openalex.org/works"
ARXIV = "https://export.arxiv.org/api/query"
NSF = "https://api.nsf.gov/services/v1/awards.json"


class FakeResponse:
    def __init__(self, body=None, status=200, headers=None):
        self.status_code = status
        self.headers = headers or {}
        self.text = body if isinstance(body, str) else json.dumps(body)

    def json(self):
        return json.loads(self.text)


class FakeTime:
    def __init__(self):
        self.now = 100.0
        self.slept = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class FakeSession:
    """Plays back a list of responses or exceptions and records each request."""

    def __init__(self, time, replies):
        self.time = time
        self.replies = list(replies)
        self.sent = []

    def get(self, url, **options):
        self.sent.append({"url": url, "at": self.time.now, **options})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


class ClientTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        self.time = FakeTime()
        self.day = date(2026, 12, 15)

    def client(self, *replies, settings=Settings(openalex_api_key=KEY)):
        self.session = FakeSession(self.time, replies)
        log = CostLog(self.dir / "_usage.json", today=lambda: self.day)
        return Client(settings, self.dir, self.session, log, self.time.clock, self.time.sleep)

    def disk(self):
        return "".join(p.read_text(encoding="utf-8") for p in self.dir.rglob("*.json"))

    def test_second_call_uses_the_cache_even_in_a_new_run(self):
        first = self.client(FakeResponse({"n": 1})).get_json(OA, {"a": 1, "b": 2})
        second_client = self.client()  # no replies, so any request would fail
        second = second_client.get_json(OA, {"b": 2, "a": 1})
        self.assertEqual(first, second)
        self.assertEqual(self.session.sent, [])
        self.assertEqual(second_client.log.hits, {"api.openalex.org": 1})

    def test_key_is_sent_as_a_header_and_never_saved(self):
        self.client(FakeResponse({"n": 1})).get_json(OA, {"api_key": KEY})
        self.assertEqual(self.session.sent[0]["headers"]["Authorization"], f"Bearer {KEY}")
        self.assertNotIn(KEY, self.session.sent[0]["url"])
        self.assertNotIn(KEY, self.disk())

    def test_key_goes_only_to_openalex_and_email_only_to_arxiv_and_nsf(self):
        settings = Settings(openalex_api_key=KEY, contact_email="me@example.org")
        client = self.client(FakeResponse({}), FakeResponse({}), FakeResponse({}), settings=settings)
        for url in (OA, NSF, "https://api.ror.org/v2/organizations"):
            client.get_json(url)
        openalex, nsf, ror = (str(s["headers"]) for s in self.session.sent)
        self.assertNotIn("me@example.org", openalex + ror)
        self.assertIn("me@example.org", nsf)
        self.assertNotIn(KEY, nsf + ror)
        self.assertNotIn("me@example.org", self.disk())

    def test_contact_details_never_reach_disk_or_the_caller(self):
        award = {"pi": ["Ada Example ada@example.edu"], "piEmail": "ada@example.edu",
                 "poPhone": "7035550100", "awardeePhone": "6095550100",
                 "abstractText": "Call 703-555-0100 or (609) 555-0100.", "fundsObligatedAmt": "130000"}
        body = self.client(FakeResponse({"award": [award]})).get_json(NSF)
        for text in (json.dumps(body), self.disk()):
            for contact in ("ada@example.edu", "7035550100", "6095550100", "555-0100"):
                self.assertNotIn(contact, text)
        self.assertEqual(body["award"][0]["pi"], ["Ada Example [removed]"])
        self.assertEqual(body["award"][0]["fundsObligatedAmt"], "130000")

    def test_text_responses_are_cleaned(self):
        text = self.client(FakeResponse("<c>code: {ann,bo}@example.edu</c>")).get_text(ARXIV)
        self.assertEqual(text, "<c>code: [removed]</c>")

    def test_scrub_keeps_identifiers_and_abstract_words(self):
        value = {"doi": "https://doi.org/10.1088/2516-1075/ae8067", "arxiv": "2608.04040",
                 "orcid": "https://orcid.org/0000-0002-1825-0097",
                 "abstract_inverted_index": {"phone": [0], "email": [1]}}
        self.assertEqual(scrub(value), value)

    def test_arxiv_calls_are_three_seconds_apart(self):
        client = self.client(FakeResponse("a"), FakeResponse("b"), FakeResponse("c"))
        for start in range(3):
            client.get_text(ARXIV, {"start": start})
        times = [s["at"] for s in self.session.sent]
        self.assertGreaterEqual(times[0] - 100.0, 3)  # an earlier run may have just ended
        self.assertTrue(all(b - a >= 3 for a, b in zip(times, times[1:])))
        self.assertFalse(self.session.sent[0]["allow_redirects"])

    def test_retries_then_succeeds_and_respects_retry_after(self):
        client = self.client(FakeResponse({}, 429, {"Retry-After": "40"}),
                             requests.ConnectionError(), FakeResponse({"ok": 1}))
        self.assertEqual(client.get_json(NSF), {"ok": 1})
        self.assertIn(40, self.time.slept)
        self.assertEqual(client.log.calls, {"api.nsf.gov": 3})

    def test_arxiv_gets_long_waits_after_too_many_requests(self):
        client = self.client(FakeResponse("", 429), FakeResponse("", 429), FakeResponse("ok"))
        self.assertEqual(client.get_text(ARXIV), "ok")
        self.assertIn(60, self.time.slept)
        self.assertIn(120, self.time.slept)

    def test_errors_are_not_cached(self):
        with self.assertRaises(FetchError) as caught:
            self.client(FakeResponse({}, 404)).get_json(OA)
        self.assertEqual(caught.exception.status, 404)
        self.assertEqual(self.client(FakeResponse({"ok": 1})).get_json(OA), {"ok": 1})

    def test_gives_up_when_asked_to_wait_too_long(self):
        with self.assertRaises(FetchError):
            self.client(FakeResponse({}, 429, {"Retry-After": "20000"})).get_json(OA)
        self.assertEqual(len(self.session.sent), 1)

    def test_damaged_cache_file_is_fetched_again(self):
        client = self.client(FakeResponse({"ok": 1}))
        path = client.cache_path(build_url(OA))
        path.parent.mkdir(parents=True)
        path.write_text('{"body": ', encoding="utf-8")
        self.assertEqual(client.get_json(OA), {"ok": 1})

    def test_forget_fetches_again(self):
        client = self.client(FakeResponse({"n": 1}), FakeResponse({"n": 2}))
        client.get_json(OA, {"a": 1})
        client.forget(OA, {"a": 1})
        client.forget(OA, {"a": 1})  # nothing saved is fine
        self.assertEqual(client.get_json(OA, {"a": 1}), {"n": 2})

    def test_missing_key_stops_before_any_request(self):
        with self.assertRaisesRegex(FetchError, "OPENALEX_API_KEY"):
            self.client(settings=Settings()).get_json(OA)
        self.assertEqual(self.session.sent, [])

    def test_daily_budget_carries_across_runs_and_resets(self):
        self.client(FakeResponse({}, headers={"x-ratelimit-cost-usd": "0.80"})).get_json(OA, {"p": 1})
        with self.assertRaises(BudgetExceeded):
            self.client().get_json(OA, {"p": 2})
        self.client().get_json(OA, {"p": 1})  # cached pages still work
        self.day = date(2026, 12, 16)
        self.client(FakeResponse({})).get_json(OA, {"p": 2})

    def test_summary_shows_calls_and_cost(self):
        client = self.client(FakeResponse({}, headers={"x-ratelimit-cost-usd": "0.0001"}))
        client.get_json(OA)
        client.get_json(OA)
        self.assertIn("api.openalex.org: 1 calls, 1 from cache, $0.0001", client.log.summary())


if __name__ == "__main__":
    unittest.main()
