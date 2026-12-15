"""NSF math and theoretical physics awards, plus NSERC grants entered by hand.

Every award becomes a dated trigger. NSF's paging repeats some awards and skips
others, so each request must fit on one page: long lists are split by date.
"""

import csv
import re
from datetime import date, timedelta
from pathlib import Path

from scanner import config
from scanner.http_cache import FetchError

NSF_URL = "https://api.nsf.gov/services/v1/awards.json"
AWARD_PAGE = "https://www.nsf.gov/awardsearch/show-award/?AWD_ID="
PAGE_LIMIT = 100
NSERC_PATH = config.DATA_DIR / "nserc_manual.csv"
NSERC_COLUMNS = ["institution", "award_date", "person", "title", "amount_cad", "program",
                 "start_date", "end_date", "source_url", "notes"]

# Each US target's name in NSF records. Canadian targets use NSERC. DOE labs and
# Flatiron had no awards under their names, so they are not covered here.
NSF_NAMES = {
    "Institute for Advanced Study": "Institute For Advanced Study",
    "SLMath (Simons Laufer Mathematical Sciences Institute)": "Mathematical Sciences Research Institute",
    "IPAM": "University of California-Los Angeles",
    "ICERM": "Brown University",
    "Kavli Institute for Theoretical Physics": "University of California-Santa Barbara",
    "Simons Center for Geometry and Physics": "SUNY at Stony Brook",
    "Massachusetts Institute of Technology (IAIFI)": "Massachusetts Institute of Technology",
    "Harvard University": "Harvard University",
    "Princeton University": "Princeton University",
    "Stanford University": "Stanford University",
    "California Institute of Technology": "California Institute of Technology",
    "University of California Berkeley": "University of California-Berkeley",
}
# Institutes whose awards go to the host university. An award belongs to the
# institute only if its title says so; the rest are shown as the parent's.
TITLE_NAMES = {
    "IPAM": r"Institute for Pure and Applied Mathematics|\bIPAM\b",
    "ICERM": r"Institute for Computational and Experimental Research in Mathematics|\bICERM\b",
    "Kavli Institute for Theoretical Physics": r"Kavli Institute for Theoretical Physics|\bKITP\b",
    "Simons Center for Geometry and Physics": r"Simons Center for Geometry and Physics",
}

MATH_DIVISIONS = {"DMS", "MMS"}  # NSF renamed the math division during our window
# Physics programs by NSF element code: particle and cosmology theory, gravity theory,
# nuclear theory, atomic and molecular theory, quantum information, AI institutes.
PHYSICS_PROGRAMS = {"128600", "124400", "128500", "128400", "728100", "132Y00"}

# AIMing is NSF's program for AI, formal methods and mathematical reasoning.
AI_FOR_MATH = re.compile(r"\bAIMing\b")


def nsf_date(day: date) -> str:
    return f"{day:%m/%d/%Y}"


def parse_nsf_date(text: str | None) -> str:
    if not text:
        return ""
    month, day, year = text.split("/")
    return f"{year}-{month}-{day}"


def fetch_awards(client, awardee: str, start: date, end: date) -> list[dict]:
    """Every award dated from start to end, inclusive."""
    response = client.get_json(NSF_URL, {
        "awardeeName": f'"{awardee}"', "dateStart": nsf_date(start), "dateEnd": nsf_date(end),
        "rpp": PAGE_LIMIT, "offset": 0})["response"]
    if "award" not in response or "metadata" not in response:
        raise FetchError(f"NSF returned no award list for {awardee}")
    total = response["metadata"]["totalCount"]
    if total > PAGE_LIMIT and start < end:
        middle = start + (end - start) // 2
        return (fetch_awards(client, awardee, start, middle)
                + fetch_awards(client, awardee, middle + timedelta(days=1), end))
    awards = {a["id"]: a for a in response["award"]}
    if len(awards) != total:
        raise FetchError(f"NSF reported {total} awards for {awardee} but returned {len(awards)}")
    return [a for a in awards.values() if a["awardeeName"].lower() == awardee.lower()]


def co_names(award: dict) -> str:
    """Current co-investigators. NSF marks people who have left with "(Former)"."""
    names = (n.replace("[removed]", "").strip() for n in award.get("coPDPI") or [])
    return "; ".join(" ".join(n.split()) for n in names if n and not n.endswith("(Former)"))


def is_relevant(award: dict) -> bool:
    if award.get("divAbbr") in MATH_DIVISIONS:
        return True
    return award.get("divAbbr") == "PHY" and (
        award.get("managingPec") in PHYSICS_PROGRAMS or "theor" in award.get("fundProgramName", "").lower())


def money(amount: float, currency: str = "$") -> str:
    if amount >= 1_000_000:
        return f"{currency}{amount / 1_000_000:.1f}M"
    return f"{currency}{amount / 1000:.0f}K"


def make_trigger(institution, scope, kind, day, person, title, amount, currency, program, start, end, url,
                 windows, notes="", co_investigators="") -> dict:
    size = f"{money(float(amount), currency)} " if amount else ""
    return {
        "date": day, "type": kind, "institution": institution, "scope": scope, "person": person,
        "co_investigators": co_investigators,
        "summary": f"{size}award{f' to {person}' if person else ''}: {title}",
        "title": title, "amount": float(amount) if amount else "", "currency": currency, "program": program,
        "start_date": start, "end_date": end, "source_url": url,
        "why_now": windows.why_now_start.isoformat() <= day <= windows.as_of.isoformat(),
        "ai_for_math": bool(AI_FOR_MATH.search(title)), "notes": notes}


def nsf_triggers(client, target: dict, windows) -> tuple[list[dict], int]:
    """Return relevant awards, and how many were skipped as other fields."""
    name = target["institution"]
    awards = fetch_awards(client, NSF_NAMES[name], windows.grants_start, windows.as_of)
    relevant = [a for a in awards if is_relevant(a)]
    triggers = []
    for award in relevant:
        title = " ".join(award["title"].split())
        pattern = TITLE_NAMES.get(name)
        scope = "own" if pattern is None or re.search(pattern, title) else "parent"
        triggers.append(make_trigger(
            name, scope, "NSF grant", parse_nsf_date(award["date"]), " ".join(award.get("pdPIName", "").split()),
            title, award.get("estimatedTotalAmt"), "$", award.get("fundProgramName", ""),
            parse_nsf_date(award.get("startDate")), parse_nsf_date(award.get("expDate")),
            AWARD_PAGE + award["id"], windows,
            f"Awarded to {award['awardeeName']}" if scope == "parent" else "", co_names(award)))
    return triggers, len(awards) - len(relevant)


def read_nserc(target_names: set, windows, path: Path = NSERC_PATH) -> list[dict]:
    """Read the hand-filled file, creating it with headers if it is missing."""
    if not path.exists():
        path.write_text(",".join(NSERC_COLUMNS) + "\n", encoding="utf-8")
    with path.open(encoding="utf-8-sig", newline="") as file:
        rows = [r for r in csv.DictReader(file) if any((v or "").strip() for v in r.values())]
    triggers = []
    for line, row in enumerate(rows, start=2):
        problem = ""
        if row["institution"] not in target_names:
            problem = "institution must match a name in targets.csv"
        elif not row["source_url"]:
            problem = "source_url is blank"
        try:
            day = date.fromisoformat(row["award_date"])
            amount = row["amount_cad"].replace(",", "").replace("$", "").strip()
            float(amount or 0)
        except ValueError:
            problem = problem or "award_date must be YYYY-MM-DD and amount_cad must be a number"
        if problem:
            raise ValueError(f"{path.name}, grant {line - 1}: {problem}")
        if windows.grants_start <= day <= windows.as_of:
            triggers.append(make_trigger(
                row["institution"], "own", "NSERC grant", day.isoformat(), row["person"], row["title"], amount,
                "C$", row["program"], row["start_date"], row["end_date"], row["source_url"], windows, row["notes"]))
    return triggers


def coverage(target: dict, nserc: list) -> str:
    """Why an account does or doesn't have grant data, so a gap is never read as zero."""
    name = target["institution"]
    if name in NSF_NAMES:
        return "NSF"
    if target["country"] == "CA":
        return "NSERC, by hand" if any(t["institution"] == name for t in nserc) else "none: NSERC not filled in yet"
    return "none: no NSF awards under this name"


def run(client, targets: list, windows, all_names: set | None = None) -> dict:
    names = {t["institution"] for t in targets}
    nserc = [t for t in read_nserc(all_names or names, windows) if t["institution"] in names]
    triggers, skipped = list(nserc), {}
    for target in targets:
        if target["institution"] in NSF_NAMES:
            found, skipped[target["institution"]] = nsf_triggers(client, target, windows)
            triggers += found
    triggers.sort(key=lambda t: (t["date"], t["title"]), reverse=True)
    return {"triggers": triggers, "skipped": skipped,
            "coverage": {t["institution"]: coverage(t, nserc) for t in targets}}
