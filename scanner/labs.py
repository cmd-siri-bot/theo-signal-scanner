"""National labs: a year of theory papers, who uses AI agents, and Energy Department awards.

The main scan reads four arXiv categories. Lab theorists publish mostly in particle,
lattice and nuclear theory, so this step reads every theory and math category instead.
It covers the labs on the target list and others that are not, and it does not change
account scores.
"""

import csv
import html
import re
import sys
from collections import Counter
from pathlib import Path

from scanner import config, hooks
from scanner.grants import make_trigger
from scanner.institutions import normalize
from scanner.market_map import is_here, works_filter
from scanner.openalex import fetch_all, short_id
from scanner.papers import ARXIV_URL, DOI_PREFIX, parse_feed

LABS_PATH = config.ROOT / "data" / "labs.csv"
AI_PATH = config.ROOT / "data" / "lab_ai_papers.csv"
AWARDS_PATH = config.ROOT / "data" / "doe_lab_awards.csv"
SELECT = ("id,doi,title,type,publication_date,primary_topic,authorships,abstract_inverted_index,ids,locations")
THEORY = ("hep-th", "hep-ph", "hep-lat", "nucl-th", "gr-qc", "math-ph", "quant-ph")
ARXIV_LINK = re.compile(r"arxiv\.org/(?:abs|pdf)/([^?#]+?)(?:v\d+)?(?:\.pdf)?$")
AI_MENTION = re.compile(r"\bLean\b|\bGPT|ChatGPT|OpenAI|\bClaude\b|\bGemini\b|\bAI\b|artificial intelligence"
                        r"|language model|\bLLM|agentic|formally verif|proof assistant|Mathlib", re.IGNORECASE)
AWARD_TYPE = "DOE lab award"
AWARD_SEARCH = "https://pamspublic.science.energy.gov/WebPAMSExternal/Interface/Awards/AwardSearchExternal.aspx"
AWARD_COLUMNS = ["award_number", "lab", "person", "title", "program_office", "program_area", "start_date", "end_date",
                 "latest_award_date", "amount_to_date", "theme", "evidence"]
THEMES = {"ai_research": "AI for reasoning, literature or scientific code", "verification": "Checking correctness",
          "theory": "Theory, math or quantum algorithms"}


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def is_theory(category: str) -> bool:
    return category in THEORY or category.startswith("math.")


def arxiv_id(work: dict) -> str:
    for place in work.get("locations") or []:
        found = ARXIV_LINK.search(place.get("landing_page_url") or "")
        if found:
            return found.group(1).lower()
    return (work["doi"] or "").lower().partition(DOI_PREFIX)[2]


def lab_papers(client, lab: dict, windows) -> dict[str, list]:
    """Map each arXiv ID to the authors who list the lab on that paper."""
    found = {}
    for work in fetch_all(client, works_filter(windows, lab["openalex_id"]), SELECT):
        if len(work["authorships"]) > config.MAX_AUTHORS:
            continue
        here = [{"id": short_id(a["author"]["id"]), "name": a["raw_author_name"]}
                for a in work["authorships"] if is_here(a, lab["openalex_id"], [], set())]
        ident = arxiv_id(work)
        if here and ident:
            found.setdefault(ident, here)
    return found


def listings(client, ids: list) -> dict[str, dict]:
    """arXiv metadata for these papers, 100 to a request."""
    papers = {}
    for start in range(0, len(ids), 100):
        batch = ids[start:start + 100]
        for paper in parse_feed(client.get_text(ARXIV_URL, {"id_list": ",".join(batch), "max_results": 100}))[1]:
            papers[paper["arxiv_id"].lower()] = paper
    return papers


def summarize(lab: dict, authors: dict, papers: dict, checked: dict, coauthors: dict, awards: list) -> dict:
    """Counts for one lab, from its papers and its Energy Department awards."""
    mine = [i for i in authors if i in papers]
    theory = [i for i in mine if is_theory(papers[i]["primary_category"])]
    people, names = Counter(), {}
    for i in theory:
        for a in authors[i]:
            key = a["id"] or normalize(a["name"])
            people[key] += 1
            names.setdefault(key, a["name"])
    own = [a for a in awards if lab["doe_name"] and a["lab"].startswith(lab["doe_name"])]
    return {
        "lab": lab, "papers": len(mine), "theory_papers": len(theory), "theory_people": len(people),
        "read_by_main_scan": sum(bool(set(papers[i]["categories"]) & set(config.ARXIV_CATEGORIES)) for i in theory),
        "ai_papers": [i for i in mine if checked.get(i, {}).get("group") in ("ai", "disclosed")],
        "top_fields": Counter(papers[i]["primary_category"] for i in theory).most_common(4),
        "most_active": [(names[k], n) for k, n in people.most_common(5)],
        "warm": {names[k]: coauthors[k]["papers"][0] for k in people if k in coauthors},
        "awards": own}


def unread(papers: dict, checked: dict) -> list[dict]:
    """Theory papers that mention AI but that nobody has read yet."""
    return [p for i, p in papers.items() if is_theory(p["primary_category"]) and i not in checked
            and AI_MENTION.search(" ".join((p["title"], p["abstract"], p["comments"])))]


def lab_triggers(awards: list, labs: list, windows) -> list[dict]:
    """Relevant awards at labs on the target list, in the trigger feed's layout."""
    rows = []
    for lab in labs:
        for a in awards:
            if (lab["target_name"] and lab["doe_name"] and a["theme"] and a["lab"].startswith(lab["doe_name"])
                    and windows.grants_start.isoformat() <= a["latest_award_date"] <= windows.as_of.isoformat()):
                rows.append(make_trigger(
                    lab["target_name"], "own", AWARD_TYPE, a["latest_award_date"], a["person"], a["title"],
                    a["amount_to_date"], "$", a["program_office"], a["start_date"], a["end_date"], AWARD_SEARCH, windows,
                    f"Award {a['award_number']}; search for that number at the source link. The date is the latest "
                    "funding action and the amount is the total so far. Listed for context, not scored"))
    return rows


def run(client, windows, coauthors: dict) -> dict:
    labs, awards = read_csv(LABS_PATH), read_csv(AWARDS_PATH)
    checked = {r["arxiv_id"]: r for r in read_csv(AI_PATH)}
    authors = {lab["lab"]: lab_papers(client, lab, windows) for lab in labs}
    papers = listings(client, sorted(set().union(*authors.values())))
    wanted = [papers[i] for i, r in checked.items() if r["group"] != "other" and i in papers]
    return {
        "labs": [summarize(lab, authors[lab["lab"]], papers, checked, coauthors, awards) for lab in labs],
        "papers": papers, "authors": authors, "checked": checked, "awards": awards,
        "hooks": {r["arxiv_id"]: r for r in hooks.run(client.settings, client.log, wanted, None)},
        "unread": unread(papers, checked), "triggers": lab_triggers(awards, labs, windows)}


def import_awards(source: Path, path: Path = AWARDS_PATH) -> int:
    """Rebuild data/doe_lab_awards.csv from the Energy Department's Excel export, keeping themes already set."""
    import pandas as pd

    old = {r["award_number"]: r for r in read_csv(path)} if path.exists() else {}
    table = pd.read_excel(source, dtype=str).dropna(how="all").fillna("")
    table.columns = [str(c).strip() for c in table.columns]

    def text(value):
        return " ".join(html.unescape(value).split())

    def day(value):
        return pd.to_datetime(value).date().isoformat() if value else ""

    rows = []
    for _, r in table.iterrows():
        before = old.get(r["Award Number"], {})
        rows.append({
            "award_number": r["Award Number"], "lab": text(r["Institution"]), "person": text(r["PI"]),
            "title": text(r["Title"]), "program_office": text(r["Program Office"]),
            "program_area": text(r["Program Area"]), "start_date": day(r["Start Date"]), "end_date": day(r["End Date"]),
            "latest_award_date": day(r["Most Recent Award Date"]), "amount_to_date": r["Amount Awarded to Date"],
            "theme": before.get("theme", ""), "evidence": before.get("evidence", "")})
    rows.sort(key=lambda r: r["award_number"])
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, AWARD_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python -m scanner.labs path/to/export.xlsx")
    print(f"Saved {import_awards(Path(sys.argv[1]))} awards to {AWARDS_PATH}")
