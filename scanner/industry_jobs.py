"""Open theory roles at each industry lab, from the public job board each lab uses.

Greenhouse, Lever and Ashby have public, keyless endpoints. Workday career sites are only used
when a lab links to one; those endpoints are what the careers pages call, not a documented
API, so every Workday result is labelled `workday (unofficial)` and the site's robots.txt is
read first. The keyword list is a guess from the start doc: read 30 matched and 30 rejected
titles in jobs.csv and adjust it.
"""

import csv
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit

from scanner import config
from scanner.http_cache import FetchError, read_json, write_json
from scanner.industry_boards import BOARDS_OUT, GREENHOUSE, LEVER, ASHBY, probe, PROBES
from scanner.industry_awards import post as _post  # noqa: F401  (same cached-POST style)

OUT = config.OUTPUT_DIR / "industry" / "jobs.csv"
INCLUDE = ["theorist", "theoretical", "physicist", "mathematician", "applied math", "applied mathematic",
           "quantum algorithm", "quantum information", "quantum error", "quantum theory", "plasma",
           "computational physics", "scientific computing", "optics", "photonics scientist",
           "research scientist", "simulation scientist", "computational scientist", "modeling scientist", "quantum research", "mathematics", "statistical mechanics"]
EXCLUDE = ["sales", "marketing", "recruit", "technician", "account executive", "business development", "customer"]
INTERN = ["intern", "co-op", "internship"]
FIELDS = ["name", "ats", "title", "team", "location", "posted", "url", "matched_keyword", "is_intern"]


def classify_title(title: str, team: str) -> tuple[str, bool]:
    text = f"{title} {team}".lower()
    if any(w in text for w in EXCLUDE):
        return "", False
    intern = any(re.search(rf"\b{w}\b", text) for w in INTERN)
    for kw in INCLUDE:
        if kw in text:
            return kw, intern
    return "", intern


def normalise(ats: str, body) -> list[dict]:
    out = []
    if ats == "greenhouse":
        for j in body.get("jobs", []):
            out.append({"title": j.get("title"), "team": "; ".join(d.get("name", "") for d in j.get("departments", [])),
                        "location": (j.get("location") or {}).get("name"), "posted": (j.get("updated_at") or "")[:10],
                        "url": j.get("absolute_url")})
    elif ats == "lever":
        for j in body:
            cat = j.get("categories") or {}
            ms = j.get("createdAt")
            posted = datetime.fromtimestamp(ms / 1000, timezone.utc).date().isoformat() if ms else ""
            out.append({"title": j.get("text"), "team": cat.get("team") or cat.get("department"),
                        "location": cat.get("location"), "posted": posted, "url": j.get("hostedUrl")})
    elif ats == "ashby":
        for j in body.get("jobs", []):
            out.append({"title": j.get("title"), "team": j.get("team") or j.get("department"),
                        "location": j.get("location"), "posted": (j.get("publishedAt") or "")[:10],
                        "url": j.get("jobUrl")})
    return out


SEARCH_WORDS = ["physicist", "theoretical", "quantum", "mathematician", "applied mathematics", "plasma",
                "computational physics", "research scientist", "scientific computing", "optics", "simulation"]
WORKDAY_PAGES = 3


def _approx_date(text: str, today=None) -> str:
    """Workday says 'Posted 4 Days Ago'. Turn that into a date, or '' when it only says 30+."""
    from datetime import date, timedelta
    today = today or date.today()
    t = (text or "").lower()
    if "today" in t:
        return today.isoformat()
    if "yesterday" in t:
        return (today - timedelta(days=1)).isoformat()
    m = re.search(r"(\d+)\+?\s+days", t)
    if m and "+" not in m.group(0):
        return (today - timedelta(days=int(m.group(1)))).isoformat()
    return ""


def _post_cached(client, url: str, body: dict):
    import hashlib, json, time
    key = hashlib.sha256((url + json.dumps(body, sort_keys=True)).encode()).hexdigest()
    host = urlsplit(url).netloc
    path = client.cache_dir / host / f"{key}.json"
    saved = read_json(path)
    if saved is not None:
        client.log.add_hit(host)
        return saved["body"]
    time.sleep(1.0)  # one request per second per host
    try:
        r = client.session.post(url, json=body, timeout=30, headers={"User-Agent": "research-signal-scanner/0.1"})
    except Exception:
        return None
    client.log.add_call(host)
    if r.status_code != 200:
        return None
    data = r.json()
    write_json(path, {"url": url, "body": data})
    return data


def fetch_workday(client, token: str) -> list[dict]:
    """token looks like tenant.wd1.myworkdayjobs.com/SiteName (optionally with /en-US/). Unofficial endpoint."""
    host, _, rest = token.partition("/")
    site = [p for p in rest.split("/") if p and not re.fullmatch(r"[a-z]{2}-[A-Z]{2}", p)][0]
    tenant = host.split(".")[0]
    api = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    seen, out = set(), []
    for word in SEARCH_WORDS:
        for page in range(WORKDAY_PAGES):
            data = _post_cached(client, api, {"appliedFacets": {}, "limit": 20, "offset": page * 20, "searchText": word})
            if not data:
                break
            for j in data.get("jobPostings", []):
                if j["externalPath"] in seen:
                    continue
                seen.add(j["externalPath"])
                out.append({"title": j.get("title"), "team": "", "location": j.get("locationsText"),
                            "posted": _approx_date(j.get("postedOn")), "url": f"https://{host}/{site}{j['externalPath']}"})
            if (page + 1) * 20 >= data.get("total", 0):
                break
    return out


def fetch_smartrecruiters(client, token: str) -> list[dict]:
    seen, out = set(), []
    for word in SEARCH_WORDS:
        try:
            data = client.get_json(f"https://api.smartrecruiters.com/v1/companies/{token}/postings",
                                   {"limit": 100, "q": word})
        except FetchError:
            continue
        for j in data.get("content", []):
            if j["id"] in seen:
                continue
            seen.add(j["id"])
            loc = j.get("location") or {}
            out.append({"title": j.get("name"), "team": (j.get("department") or {}).get("label", ""),
                        "location": ", ".join(x for x in (loc.get("city"), loc.get("country")) if x),
                        "posted": (j.get("releasedDate") or "")[:10],
                        "url": f"https://jobs.smartrecruiters.com/{token}/{j['id']}"})
    return out


def run(client) -> dict:
    with BOARDS_OUT.open(newline="", encoding="utf-8") as f:
        boards = list(csv.DictReader(f))
    probes = read_json(PROBES) or {}
    rows, summary = [], []
    for b in boards:
        ats, token, name = b["ats"], b["token"], b["name"]
        entry = {"name": name, "ats": ats, "theory_roles_open": "", "intern_roles_open": "", "roles_seen": "",
                 "newest_theory_posting": "", "notes": ""}
        status = b["status"]
        if ats in ("workday", "smartrecruiters") and status == "linked":
            jobs = (fetch_workday if ats == "workday" else fetch_smartrecruiters)(client, token)
            theory = interns = 0
            newest = ""
            for jb in jobs:
                kw, intern = classify_title(jb["title"] or "", jb["team"] or "")
                if kw:
                    if intern:
                        interns += 1
                    else:
                        theory += 1
                        newest = max(newest, jb["posted"] or "")
                    rows.append({"name": name, "ats": ats, **jb, "matched_keyword": kw, "is_intern": intern})
            entry.update(theory_roles_open=theory, intern_roles_open=interns, roles_seen=f"{len(jobs)} (keyword search only)",
                         newest_theory_posting=newest,
                         notes="searched by theory keywords, so roles_seen is not the whole board" + (
                             "; Workday endpoint is unofficial" if ats == "workday" else ""))
            summary.append(entry)
            continue
        if ats not in ("greenhouse", "lever", "ashby") or status in ("check", "not_found"):
            entry["notes"] = ("not checked: " + (b["notes"] or "no job board found")) if ats not in (
                "greenhouse", "lever", "ashby") else f"not counted: board match is '{status}', needs a person to confirm"
            summary.append(entry)
            continue
        template = {"greenhouse": GREENHOUSE + "/jobs?content=true", "lever": LEVER, "ashby": ASHBY + "?includeCompensation=true"}[ats]
        body = probe(client, template, token, probes)
        if body is None:
            entry["notes"] = "board returned not found"
            summary.append(entry)
            continue
        jobs = normalise(ats, body)
        theory = interns = 0
        newest = ""
        for j in jobs:
            kw, intern = classify_title(j["title"] or "", j["team"] or "")
            if kw:
                if intern:
                    interns += 1
                else:
                    theory += 1
                    newest = max(newest, j["posted"] or "")
                rows.append({"name": name, "ats": ats, **j, "matched_keyword": kw, "is_intern": intern})
        entry.update(theory_roles_open=theory, intern_roles_open=interns, roles_seen=len(jobs), newest_theory_posting=newest)
        summary.append(entry)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    for path, data, fields in ((OUT, rows, FIELDS), (OUT.with_name("jobs_summary.csv"), summary, list(summary[0]))):
        with path.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            w.writerows(data)
    return {"jobs": rows, "summary": summary}
