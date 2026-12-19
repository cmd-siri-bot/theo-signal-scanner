"""Named researchers at each top-25 industry lab, from their own published papers (OpenAlex).

A person is listed when a physics or mathematics paper from the past 12 months names the lab as
their affiliation. Only professional data is stored: name, OpenAlex author ID, lab, paper
titles and dates. No emails, phone numbers or personal pages. Institution matches are
checked by name; anything unsure is labelled `check`.
"""

import csv
import re
from collections import defaultdict
from datetime import date, timedelta

from scanner import config
from scanner.industry_boards import name_core, norm
from scanner.industry_merge import DIR
from scanner.openalex import API, fetch_all, short_id

PHYSICS_MATH_FIELDS = "primary_topic.field.id:31|26"  # Physics and Astronomy, Mathematics
PEOPLE_PER_LAB = 6
MAX_WORKS = 400


def find_institution(client, lab: str) -> dict:
    data = client.get_json(API + "institutions", {
        "search": " ".join(name_core(lab)), "filter": "type:company|facility|nonprofit|other",
        "select": "id,display_name,type,country_code,works_count", "per_page": 8})
    core = " ".join(name_core(lab))
    best = None
    for r in data.get("results", []):
        shown = re.sub(r"\(.*?\)", "", r["display_name"])  # drop the "(United States)" suffix
        n = norm(shown)
        n_core = " ".join(name_core(shown))
        record = {"id": short_id(r["id"]), "name": r["display_name"], "works": r["works_count"]}
        if n == norm(lab) or n_core == core:
            return {**record, "match": "exact"}
        if " dba " in f" {n} " and n.split(" dba ")[-1].strip() == core and best is None:
            best = {**record, "match": "likely"}  # e.g. "ColdQuanta, Inc., DBA Infleqtion"
    return best or {"id": "", "name": "", "match": "not_found", "works": 0}


def run(client, top: list[dict], as_of: date | None = None) -> list[dict]:
    as_of = as_of or date.today()
    start = (as_of - timedelta(days=365)).isoformat()
    people = []
    for lab in top:
        inst = find_institution(client, lab["name"])
        if not inst["id"]:
            people.append({"lab": lab["name"], "person": "", "notes": "no OpenAlex institution record found"})
            continue
        works = fetch_all(client, f"authorships.institutions.id:{inst['id']},from_publication_date:{start},{PHYSICS_MATH_FIELDS}",
                          "id,title,publication_date,doi,authorships,primary_topic")[:MAX_WORKS]
        by_author = defaultdict(lambda: {"name": "", "works": []})
        for w in works:
            for a in w.get("authorships", []):
                if any(short_id(i["id"]) == inst["id"] for i in a.get("institutions", [])):
                    aid = short_id(a["author"]["id"])
                    by_author[aid]["name"] = a["author"]["display_name"]
                    by_author[aid]["works"].append(w)
        ranked = sorted(by_author.items(), key=lambda kv: (-len(kv[1]["works"]), kv[1]["name"]))[:PEOPLE_PER_LAB]
        for aid, info in ranked:
            latest = max(info["works"], key=lambda w: w["publication_date"] or "")
            topic = (latest.get("primary_topic") or {}).get("display_name", "")
            people.append({
                "lab": lab["name"], "person": info["name"], "openalex_author_id": aid,
                "affiliation_as_listed": inst["name"], "institution_match": inst["match"],
                "papers_12m_at_lab": len(info["works"]), "latest_paper": latest["title"],
                "latest_paper_date": latest["publication_date"], "latest_paper_doi": latest.get("doi") or "",
                "topic": topic, "needs_review": True,
                "notes": "" if inst["match"] == "exact" else "institution matched by name only; confirm it is this company",
            })
        if not ranked:
            people.append({"lab": lab["name"], "person": "", "institution_match": inst["match"],
                           "notes": f"no physics or maths papers listing {inst['name']} in the past 12 months"})
    path = DIR / "people.csv"
    keys = list(dict.fromkeys(k for p in people for k in p))
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(people)
    return people
