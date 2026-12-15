"""Cached, paced HTTP GETs, with contact details removed and costs logged.

Contact details are removed before a response is saved or returned, because NSF
includes emails and phone numbers in every award.
"""

import hashlib
import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import requests

from scanner import config

OPENALEX_HOST = "api.openalex.org"
EMAIL_HOSTS = {"export.arxiv.org", "api.nsf.gov"}  # only these may get CONTACT_EMAIL
SECRET_PARAMS = {"api_key", "mailto"}

CONTACT_KEYS = {"email", "phone", "fax", "piemail", "poemail", "piphone", "pophone", "awardeephone"}
EMAIL_RE = re.compile(r"(?:\{[^{}@]*\}|[\w.+%-]+)@[\w-]+(?:\.[\w-]+)+")
PHONE_RE = re.compile(r"(?<![\w/.-])(?:\+?1[-. ]?)?(?:\(\d{3}\) ?|\d{3}[-. ])\d{3}[-. ]\d{4}(?![\w-])")

RETRY_STATUSES = {429, 500, 502, 503, 504}
MAX_ATTEMPTS = 4
SLOW_DOWN_WAIT = 60  # first wait after a strict host says we are calling too often
MAX_WAIT = 310  # new OpenAlex accounts are paced in 5-minute blocks


class FetchError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class BudgetExceeded(RuntimeError):
    pass


def scrub_text(text: str) -> str:
    return PHONE_RE.sub("[removed]", EMAIL_RE.sub("[removed]", text))


def scrub(value):
    """Remove contact fields, and any email or phone number inside text."""
    if isinstance(value, str):
        return scrub_text(value)
    if isinstance(value, list):
        return [scrub(item) for item in value]
    if isinstance(value, dict):
        clean = {}
        for key, item in value.items():
            if key == "abstract_inverted_index" and isinstance(item, dict):
                # Keys here are words from the abstract, so "phone" is not a field name.
                clean[key] = {w: p for w, p in item.items() if not EMAIL_RE.search(w)}
            elif key.lower() not in CONTACT_KEYS:
                clean[key] = scrub(item)
        return clean
    return value


def build_url(url: str, params: dict | None = None) -> str:
    """One canonical URL per request, with keys and emails left out."""
    parts = urlsplit(url)
    pairs = parse_qsl(parts.query, keep_blank_values=True)
    pairs += [(k, str(v)) for k, v in (params or {}).items()]
    pairs = sorted(p for p in pairs if p[0].lower() not in SECRET_PARAMS)
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path, urlencode(pairs), ""))


def write_json(path: Path, value) -> None:
    """Write through a temporary file, so a stopped run can't leave half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    os.replace(temp, path)


def read_json(path: Path):
    """Return the saved value, or None if it is missing or damaged."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None


class CostLog:
    """Counts calls and cost for this run, and today's OpenAlex spend across runs."""

    def __init__(self, path: Path, today=lambda: datetime.now(timezone.utc).date()):
        self.path = path
        self.today = today
        self.calls: dict[str, int] = {}
        self.hits: dict[str, int] = {}
        self.usd: dict[str, float] = {}
        self.lock = threading.Lock()  # Claude calls run in parallel

    def spent_today(self, service: str) -> float:
        saved = read_json(self.path) or {}
        return saved.get(self.today().isoformat(), {}).get(service, 0.0)

    def add_hit(self, service: str) -> None:
        with self.lock:
            self.hits[service] = self.hits.get(service, 0) + 1

    def add_call(self, service: str, usd: float = 0.0) -> None:
        with self.lock:
            self.calls[service] = self.calls.get(service, 0) + 1
            self.usd[service] = self.usd.get(service, 0.0) + usd
            if usd:
                saved = read_json(self.path) or {}
                day = saved.setdefault(self.today().isoformat(), {})
                day[service] = day.get(service, 0.0) + usd
                write_json(self.path, saved)

    def summary(self) -> str:
        lines = ["API use this run:"]
        for name in sorted(set(self.calls) | set(self.hits)):
            lines.append(
                f"  {name}: {self.calls.get(name, 0)} calls, "
                f"{self.hits.get(name, 0)} from cache, ${self.usd.get(name, 0.0):.4f}"
            )
        lines.append(f"  Estimated total: ${sum(self.usd.values()):.4f}")
        return "\n".join(lines)


class Client:
    """Sends one request at a time, over one session."""

    def __init__(self, settings, cache_dir: Path = config.CACHE_DIR, session=None,
                 log: CostLog | None = None, clock=time.monotonic, sleep=time.sleep):
        self.settings = settings
        self.cache_dir = cache_dir
        self.session = session or requests.Session()
        self.log = log or CostLog(cache_dir / "_usage.json")
        self.clock = clock
        self.sleep = sleep
        self.last_request: dict[str, float] = {}

    def get_json(self, url: str, params: dict | None = None):
        return self._get(url, params, as_json=True)

    def get_text(self, url: str, params: dict | None = None) -> str:
        return self._get(url, params, as_json=False)

    def forget(self, url: str, params: dict | None = None) -> None:
        """Drop a saved response that turned out to be bad, so it is fetched again."""
        self.cache_path(build_url(url, params)).unlink(missing_ok=True)

    def cache_path(self, full_url: str) -> Path:
        digest = hashlib.sha256(full_url.encode("utf-8")).hexdigest()
        return self.cache_dir / urlsplit(full_url).netloc / f"{digest}.json"

    def _get(self, url, params, as_json):
        full_url = build_url(url, params)
        host = urlsplit(full_url).netloc
        path = self.cache_path(full_url)
        saved = read_json(path)
        if saved is not None:
            self.log.add_hit(host)
            return saved["body"]

        response = self._fetch(full_url, host)
        if as_json:
            try:
                body = scrub(response.json())
            except ValueError:
                raise FetchError(f"{full_url} did not return JSON") from None
        else:
            body = scrub_text(response.text)
        fetched_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        write_json(path, {"url": full_url, "fetched_at": fetched_at, "body": body})
        return body

    def _headers(self, host: str) -> dict:
        agent = "research-signal-scanner/0.1"
        if self.settings.contact_email and host in EMAIL_HOSTS:
            agent += f" (mailto:{self.settings.contact_email})"
        headers = {"User-Agent": agent}
        if host == OPENALEX_HOST:
            # A header, not a URL parameter, so the key can't show up in an error message.
            headers["Authorization"] = f"Bearer {self.settings.openalex_api_key}"
        return headers

    def _pace(self, host: str) -> None:
        interval = config.MIN_INTERVAL.get(host, config.DEFAULT_INTERVAL)
        last = self.last_request.get(host)
        if last is not None:
            wait = last + interval - self.clock()
        else:
            # An earlier run may have just finished, so strict hosts wait before call one.
            wait = interval if host in config.MIN_INTERVAL else 0
        if wait > 0:
            self.sleep(wait)

    def _check_openalex(self) -> None:
        if not self.settings.openalex_api_key:
            raise FetchError("OPENALEX_API_KEY is missing. Add it to .env.")
        spent = self.log.spent_today(OPENALEX_HOST)
        if spent >= config.OPENALEX_DAILY_STOP_USD:
            raise BudgetExceeded(
                f"OpenAlex spend today is ${spent:.2f}, at the "
                f"${config.OPENALEX_DAILY_STOP_USD:.2f} stop. Run again tomorrow to resume from the cache."
            )

    def _fetch(self, full_url: str, host: str):
        problem, status = "", None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            if host == OPENALEX_HOST:
                self._check_openalex()
            self._pace(host)
            response = None
            try:
                response = self.session.get(
                    full_url, headers=self._headers(host), timeout=60,
                    # A redirect is a second request, which would break a strict host's pacing.
                    allow_redirects=host not in config.MIN_INTERVAL,
                )
            except (requests.ConnectionError, requests.Timeout) as error:
                problem, status = type(error).__name__, None
            finally:
                self.last_request[host] = self.clock()
            self.log.add_call(host, self._cost(host, response))

            wait = 2.0 ** attempt
            if response is not None and response.status_code == 429 and host in config.MIN_INTERVAL:
                wait = SLOW_DOWN_WAIT * 2.0 ** (attempt - 1)
            if response is not None:
                status = response.status_code
                if status == 200:
                    return response
                problem = f"HTTP {status}"
                if status not in RETRY_STATUSES:
                    break
                try:
                    wait = max(wait, float(response.headers.get("Retry-After", 0)))
                except ValueError:
                    pass  # Retry-After can also be a date; keep the default wait
            if wait > MAX_WAIT:
                problem += f", and the server asked us to wait {wait:.0f} seconds"
                break
            if attempt < MAX_ATTEMPTS:
                self.sleep(wait)
        raise FetchError(f"{full_url} failed: {problem}", status)

    @staticmethod
    def _cost(host: str, response) -> float:
        if host != OPENALEX_HOST or response is None:
            return 0.0
        try:
            return float(response.headers["x-ratelimit-cost-usd"])
        except (KeyError, ValueError):
            # No cost reported: assume the price of a search if it worked.
            return 0.001 if response.status_code == 200 else 0.0
