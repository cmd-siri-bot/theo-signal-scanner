"""US federal awards (contracts and grants, including SBIR/STTR) to each industry lab.

Source: USAspending `POST /api/v2/search/spending_by_award/`, public, no key. Parameter
names come from its API contract (usaspending_api/api_contracts/contracts/v2/search/
spending_by_award.md). `recipient_search_text` is a fuzzy text search, so every returned
recipient name is compared with the lab's name:

    exact   recipient name equals the lab's name once legal suffixes are dropped
    likely  recipient name starts with the lab's name (e.g. "IONQ FEDERAL LLC")
    check   anything else. Kept in matches.csv, NOT counted until a person marks it ok.

Reviewed decisions live in data/award_matches_reviewed.csv (name, recipient, decision).
Giant companies only count awards whose description mentions research words.
"""

import csv
import hashlib
import json
import time
from datetime import date, timedelta
from pathlib import Path

from scanner import config
from scanner.http_cache import FetchError, read_json, write_json
from scanner.industry_boards import load_targets, name_core, norm

URL = "https://api.usaspending.gov/api/v2/search/spending_by_award/"
HOST = "api.usaspending.gov"
OUT_DIR = config.OUTPUT_DIR / "industry"
REVIEWED = config.DATA_DIR / "award_matches_reviewed.csv"

CONTRACT_CODES = ["A", "B", "C", "D"]
GRANT_CODES = ["02", "03", "04", "05"]
FIELDS = ["Award ID", "Recipient Name", "Start Date", "End Date", "Award Amount", "Awarding Agency",
          "Awarding Sub Agency", "Description"]
YEARS = 5
PAGE_SIZE = 100
MAX_PAGES = 5

GIANTS = {"IBM", "NVIDIA", "Lockheed Martin", "Boeing", "Raytheon", "Northrop Grumman", "L3Harris Technologies",
          "Honeywell", "Leidos", "Booz Allen Hamilton", "BAE Systems", "General Motors", "Intel", "Cisco Systems",
          "Qualcomm", "Hewlett Packard Enterprise", "Advanced Micro Devices", "JPMorgan Chase", "Wells Fargo",
          "Visa", "Shell", "Applied Materials", "Western Digital", "Teledyne Technologies", "Fujitsu", "Nokia"}
RESEARCH_WORDS = ("research", "quantum", "physics", "plasma", "fusion", "photonic", "mathematic", "algorithm",
                  "simulation", "theor", "sbir", "sttr")
STOP_SUFFIX = {"inc", "llc", "corp", "corporation", "co", "company", "ltd", "lp", "the", "of", "america", "us", "usa"}


def post(client, body: dict):
    """One cached POST. Paced like every other host; the body is part of the cache key."""
    key = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    path = client.cache_dir / HOST / f"{key}.json"
    saved = read_json(path)
    if saved is not None:
        client.log.add_hit(HOST)
        return saved["body"]
    last_error = None
    for attempt in range(1, 5):
        client._pace(HOST)
        try:
            response = client.session.post(URL, json=body, timeout=90,
                                           headers={"User-Agent": "research-signal-scanner/0.1"})
        except Exception as error:  # network trouble: wait and retry
            last_error = type(error).__name__
            client.sleep(2.0 ** attempt)
            continue
        finally:
            client.last_request[HOST] = client.clock()
        client.log.add_call(HOST)
        if response.status_code == 200:
            data = response.json()
            write_json(path, {"url": URL, "body": data})
            return data
        last_error = f"HTTP {response.status_code}"
        if response.status_code not in (429, 500, 502, 503, 504):
            break
        client.sleep(2.0 ** attempt * 2)
    raise FetchError(f"USAspending POST failed: {last_error}", None)


def load_aliases() -> dict:
    path = config.DATA_DIR / "industry_aliases.csv"
    if not path.exists():
        return {}
    with path.open(newline="", encoding="utf-8") as f:
        return {r["name"]: r["search_text"] for r in csv.DictReader(f)}


GENERIC_FIRST = {"quantum", "general", "advanced", "applied", "western", "vector", "atom", "pacific", "focused",
                 "type", "photonic", "marathon", "commonwealth", "robert", "analog", "oxford", "the", "mitsubishi",
                 "toyota", "hewlett", "northrop", "booz", "wells", "johns", "jhu", "american", "national", "united"}


def first_word(lab: str) -> str | None:
    words = [w for w in name_core(lab) if w not in STOP_SUFFIX]
    if words and len(words[0]) >= 5 and words[0] not in GENERIC_FIRST:
        return words[0]
    return None


def classify(lab: str, recipient: str) -> str:
    core = [w for w in name_core(lab)]
    rec = [w for w in norm(recipient).split() if w not in STOP_SUFFIX]
    core_ns = [w for w in core if w not in STOP_SUFFIX]
    if rec == core_ns:
        return "exact"
    if rec[: len(core_ns)] == core_ns and core_ns:
        return "likely"
    first = first_word(lab)
    if first and rec == [first]:
        return "likely"  # e.g. "RIGETTI & CO, LLC" for Rigetti Computing
    return "check"


def search(client, lab: str, codes: list[str], start: str, end: str, text: str | None = None) -> list[dict]:
    rows = []
    for page in range(1, MAX_PAGES + 1):
        body = {
            "filters": {"recipient_search_text": [text or " ".join(name_core(lab))], "award_type_codes": codes,
                        "time_period": [{"start_date": start, "end_date": end}]},
            "fields": FIELDS, "limit": PAGE_SIZE, "page": page, "sort": "Award Amount", "order": "desc",
        }
        data = post(client, body)
        rows += data.get("results", [])
        if page == 1 and not rows and not text:
            first = first_word(lab)
            if first and first != body["filters"]["recipient_search_text"][0]:
                return search(client, lab, codes, start, end, first)
        if not data.get("page_metadata", {}).get("hasNext"):
            break
    return rows


def load_reviewed() -> dict:
    if not REVIEWED.exists():
        return {}
    with REVIEWED.open(newline="", encoding="utf-8") as f:
        return {(r["name"], r["recipient"]): r["decision"] for r in csv.DictReader(f)}


def run(client, as_of: date | None = None, limit: int | None = None) -> dict:
    as_of = as_of or date.today()
    start = (as_of - timedelta(days=365 * YEARS)).isoformat()
    end = as_of.isoformat()
    reviewed = load_reviewed()
    aliases = load_aliases()
    awards, matches, summary = [], {}, []
    for target in load_targets()[:limit]:
        lab = target["name"]
        alias = aliases.get(lab)
        kept = []
        for kind, codes in (("contract", CONTRACT_CODES), ("grant", GRANT_CODES)):
            for r in search(client, lab, codes, start, end, alias):
                recipient = r.get("Recipient Name") or ""
                label = classify(alias or lab, recipient)
                decision = reviewed.get((lab, recipient), "")
                matches.setdefault((lab, recipient), {"name": lab, "recipient": recipient, "label": label,
                                                      "decision": decision, "awards": 0, "usd": 0.0})
                m = matches[(lab, recipient)]
                m["awards"] += 1
                m["usd"] += r.get("Award Amount") or 0
                counted = label in ("exact", "likely") or decision == "ok"
                if decision == "no":
                    counted = False
                text = (r.get("Description") or "").lower()
                research = any(w in text for w in RESEARCH_WORDS)
                if lab in GIANTS and not research:
                    counted = False
                row = {"name": lab, "recipient": recipient, "award_id": r.get("Award ID"), "type": kind,
                       "amount": r.get("Award Amount"), "agency": r.get("Awarding Agency"),
                       "sub_agency": r.get("Awarding Sub Agency"), "start_date": r.get("Start Date"),
                       "end_date": r.get("End Date"), "description": r.get("Description"),
                       "match": label, "counted": counted, "research_words": research}
                awards.append(row)
                if counted:
                    kept.append(row)
        total = sum(a["amount"] or 0 for a in kept)
        res = [a for a in kept if a["research_words"]]
        recent = [a for a in kept if (a["start_date"] or "") >= (as_of - timedelta(days=365)).isoformat()]
        summary.append({
            "name": lab, "us_awards_5y_count": len(kept), "us_awards_5y_total": round(total),
            "latest_award_date": max((a["start_date"] or "" for a in kept), default=""),
            "research_awards_5y_count": len(res),
            "research_awards_5y_total": round(sum(a["amount"] or 0 for a in res)),
            "awards_last_12m": len(recent),
            "capped": len(kept) >= PAGE_SIZE * MAX_PAGES,
            "top_agencies": "; ".join(dict.fromkeys(a["agency"] for a in sorted(
                kept, key=lambda a: -(a["amount"] or 0)) if a["agency"]).keys())[:200] if kept else "",
            "unreviewed_matches": sum(1 for (n, _), m in matches.items() if n == lab and m["label"] == "check"
                                      and not m["decision"]),
            "notes": "" if kept else "no counted awards; see matches.csv for names to review",
        })
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    _write(OUT_DIR / "awards_us.csv", awards)
    _write(OUT_DIR / "matches.csv", sorted(matches.values(), key=lambda m: (m["name"], -m["usd"])))
    _write(OUT_DIR / "awards_summary.csv", summary)
    return {"awards": awards, "summary": summary}


def _write(path: Path, rows: list[dict]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
