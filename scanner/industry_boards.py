"""Find which public job board (Greenhouse, Lever or Ashby) each industry lab uses.

industry_targets_v0.csv has no website column, so we can't read each careers page.
Instead we try a few likely board names on each service and keep a hit only when the
board plainly belongs to that company. Anything unsure is labelled `check`, and a person
reads every `check` row before it counts. Hand-filled boards go in data/boards_manual.csv.
"""

import csv
import re
from pathlib import Path

from scanner import config
from scanner.http_cache import FetchError, read_json, write_json

TARGETS = config.DATA_DIR / "industry_targets_v0.csv"
MANUAL = config.DATA_DIR / "boards_manual.csv"
BOARDS_OUT = config.OUTPUT_DIR / "industry" / "boards.csv"
PROBES = config.CACHE_DIR / "industry_board_probes.json"  # 404s aren't cached by the client

GREENHOUSE = "https://boards-api.greenhouse.io/v1/boards/{token}"
LEVER = "https://api.lever.co/v0/postings/{token}?mode=json"
ASHBY = "https://api.ashbyhq.com/posting-api/job-board/{token}"

SUFFIXES = {"inc", "corp", "corporation", "co", "company", "llc", "ltd", "technologies", "technology",
            "systems", "holdings", "group", "the"}
BOARD_FIELDS = ["name", "ats", "token", "status", "jobs_seen", "notes"]


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def name_core(name: str) -> list[str]:
    words = [w for w in norm(name).split() if w not in SUFFIXES]
    return words or norm(name).split()


def candidate_tokens(name: str) -> list[str]:
    words = name_core(name)
    full = norm(name).split()
    out = ["".join(words), "-".join(words), "".join(full), "-".join(full)]
    return list(dict.fromkeys(t for t in out if t))


def load_targets(path: Path = TARGETS) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load_manual(path: Path = MANUAL) -> dict:
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {r["name"]: r for r in csv.DictReader(f)}


def probe(client, template: str, token: str, probes: dict):
    """GET one board. Returns the body, or None if it doesn't exist."""
    url = template.format(token=token)
    if probes.get(url) == "missing":
        return None
    try:
        body = client.get_json(url)  # hits are cached by the client; misses are recorded here
    except FetchError as error:
        if error.status in (404, 400):
            probes[url] = "missing"
            write_json(PROBES, probes)
            return None
        raise
    return body


def mentions_company(texts: list[str], name: str) -> bool:
    core = " ".join(name_core(name))
    return any(core in norm(t) for t in texts)


def judge(ats: str, name: str, body) -> tuple[str, int, str]:
    """Return (status, jobs seen, notes). status is exact, likely or check."""
    if ats == "greenhouse":
        board_name = norm(str(body.get("name", ""))) if isinstance(body, dict) else ""
        core = " ".join(name_core(name))
        if board_name and (core == board_name or core in board_name or board_name in core):
            return "exact", -1, f"board is named '{body['name']}'"
        return "check", -1, f"board is named '{body.get('name', '')}', not obviously {name}"
    jobs = body if isinstance(body, list) else body.get("jobs", [])
    texts = []
    for job in jobs[:40]:
        texts += [str(job.get("text", "")), str(job.get("descriptionPlain", "")),
                  str(job.get("title", "")), str(job.get("descriptionHtml", ""))[:3000]]
    if not jobs:
        return "check", 0, "board exists but has no open roles; can't confirm the company"
    if mentions_company(texts, name):
        return "likely", len(jobs), "company name appears in its postings"
    return "check", len(jobs), "postings don't mention the company name"


SITES = config.DATA_DIR / "industry_sites.csv"
CAREER_PATHS = ["/careers", "/jobs", "/company/careers", "/about/careers", "/careers/", ""]
ATS_LINKS = [
    ("greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([A-Za-z0-9_-]+)")),
    ("greenhouse", re.compile(r"greenhouse\.io/embed/job_board(?:/js)?\?for=([A-Za-z0-9_-]+)")),
    ("lever", re.compile(r"jobs\.(?:eu\.)?lever\.co/([A-Za-z0-9_-]+)")),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_.%-]+)")),
    ("workday", re.compile(r"([A-Za-z0-9-]+\.wd\d+\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?[A-Za-z0-9_-]+)")),
    ("smartrecruiters", re.compile(r"(?:careers|jobs)\.smartrecruiters\.com/([A-Za-z0-9_-]+)")),
    ("icims", re.compile(r"([A-Za-z0-9-]+\.icims\.com)")),
    ("taleo", re.compile(r"([A-Za-z0-9-]+\.taleo\.net)")),
    ("successfactors", re.compile(r"([A-Za-z0-9.-]+\.successfactors\.(?:com|eu))")),
]
IGNORE_TOKENS = {"embed", "js", "api", "v1", "boards"}


def load_sites() -> dict:
    with SITES.open(newline="", encoding="utf-8") as f:
        return {r["name"]: r["domain"] for r in csv.DictReader(f)}


def fetch_page(client, url: str):
    """One quick try (15 s, no retries) so a slow corporate site can't stall the run. Cached on disk."""
    import hashlib
    path = client.cache_dir / "careers_pages" / (hashlib.sha256(url.encode()).hexdigest() + ".json")
    saved = read_json(path)
    if saved is not None:
        return saved["body"]
    host = url.split("/")[2]
    client._pace(host)
    try:
        response = client.session.get(url, timeout=15, headers={"User-Agent": "research-signal-scanner/0.1"})
    except Exception:
        return None
    finally:
        client.last_request[host] = client.clock()
    client.log.add_call(host)
    if response.status_code != 200:
        return None
    from scanner.http_cache import scrub_text
    body = scrub_text(response.text)
    write_json(path, {"url": url, "body": body})
    return body


def read_careers_page(client, domain: str, probes: dict):
    """Look for an ATS link on the company's own careers pages. Returns (ats, token, url) or None."""
    for path in CAREER_PATHS:
        url = f"https://{domain}{path}"
        if probes.get(url) == "missing":
            continue
        html = fetch_page(client, url)
        if html is None:
            probes[url] = "missing"
            write_json(PROBES, probes)
            continue
        for ats, pattern in ATS_LINKS:
            for token in pattern.findall(html):
                if token.lower() not in IGNORE_TOKENS:
                    return ats, token, url
    return None


def find_one(client, target: dict, probes: dict, sites: dict | None = None) -> dict:
    name = target["name"]
    domain = (sites or {}).get(name)
    if domain:
        link = read_careers_page(client, domain, probes)
        if link:
            ats, token, url = link
            seen, status = "", "linked"
            if ats in ("greenhouse", "lever", "ashby"):
                template = {"greenhouse": GREENHOUSE + "/jobs", "lever": LEVER, "ashby": ASHBY}[ats]
                body = probe(client, template, token, probes)
                if body is None:
                    status = "check"
                else:
                    seen = len(body) if isinstance(body, list) else len(body.get("jobs", []))
            return {"name": name, "ats": ats, "token": token, "status": status, "jobs_seen": seen,
                    "notes": f"link found on {url}"}
    for token in candidate_tokens(name):
        for ats, template in (("greenhouse", GREENHOUSE), ("lever", LEVER), ("ashby", ASHBY)):
            body = probe(client, template, token, probes)
            if body is None:
                continue
            status, seen, notes = judge(ats, name, body)
            if ats == "greenhouse":
                jobs = client.get_json(template.format(token=token) + "/jobs")
                seen = len(jobs.get("jobs", []))
            return {"name": name, "ats": ats, "token": token, "status": status,
                    "jobs_seen": seen, "notes": notes}
    return {"name": name, "ats": "", "token": "", "status": "not_found", "jobs_seen": "",
            "notes": "no Greenhouse, Lever or Ashby board under the likely names; "
                     "may use Workday or its own site. Fill data/boards_manual.csv if known"}


def run(client, limit: int | None = None) -> list[dict]:
    targets = load_targets()[:limit]
    probes = read_json(PROBES) or {}
    manual = load_manual()
    sites = load_sites()
    rows = []
    for target in targets:
        if target["name"] in manual:
            m = manual[target["name"]]
            rows.append({"name": target["name"], "ats": m["ats"], "token": m["token"],
                         "status": "manual", "jobs_seen": "", "notes": m.get("notes", "")})
        else:
            rows.append(find_one(client, target, probes, sites))
    BOARDS_OUT.parent.mkdir(parents=True, exist_ok=True)
    with BOARDS_OUT.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=BOARD_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    return rows
