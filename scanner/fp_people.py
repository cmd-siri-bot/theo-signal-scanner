"""Find FirstPrinciples people in OpenAlex, and the co-authors who could introduce us.

Names are not enough: 80 profiles match "Christopher Stewart". A profile is high
confidence only if one of its papers lists FirstPrinciples as the author's
affiliation, or if it shares an ORCID with a profile that does.

Results go to data/fp_researchers.csv. To accept a profile from the to_confirm
column, move its ID to openalex_author_id and set confidence to "confirmed".
Later runs leave confirmed rows alone.
"""

import csv
import os
import re
from pathlib import Path

from scanner import config
from scanner.institutions import normalize

API = "https://api.openalex.org/"
PEOPLE_PATH = config.DATA_DIR / "fp_researchers.csv"
ADDED_COLUMNS = ["to_confirm", "evidence"]
TRUSTED = ("high", "confirmed")

AFFILIATION_QUERIES = ['"FirstPrinciples"', '"First Principles" Toronto']

# OpenAlex field IDs: computer science, mathematics, physics.
RELEVANT_FIELDS = {"17", "26", "31"}

# Profiles where OpenAlex has merged two people. Only relevant fields are kept.
MIXED_PROFILES = {"A5005344298"}  # Xingyang Yu, mixed with a Harbin author


def short_id(url: str | None) -> str:
    return (url or "").rsplit("/", 1)[-1]


def name_key(name: str) -> frozenset:
    """Match "Davila, Randy" to "Randy Davila"."""
    return frozenset(normalize(name).split())


def is_firstprinciples(text: str) -> bool:
    """True for the company, not for phrases like "Simulations from First Principles"."""
    plain = normalize(text)
    return bool(re.search(r"\bfirstprinciples\b", plain)) or (
        "first principles" in plain and "toronto" in plain)


def staff_papers(client) -> list[dict]:
    """Every author who lists FirstPrinciples as an affiliation, one row per paper."""
    found = {}
    for query in AFFILIATION_QUERIES:
        for work in fetch_all(client, f"raw_affiliation_strings.search:{query}", "id,title,doi,authorships"):
            for authorship in work["authorships"]:
                if any(is_firstprinciples(s) for s in authorship["raw_affiliation_strings"]):
                    name = authorship["raw_author_name"]
                    found[work["id"], name_key(name)] = {
                        "name": name, "author_id": short_id(authorship["author"]["id"]), "title": work["title"]}
    return list(found.values())


def fetch_all(client, filter_text: str, select: str, entity: str = "works") -> list[dict]:
    results, page = [], 1
    while True:
        data = client.get_json(API + entity, {
            "filter": filter_text, "select": select, "per_page": 100, "page": page})
        results += data["results"]
        if not data["results"] or len(results) >= data["meta"]["count"]:
            return results
        page += 1


def recent_places(profile: dict) -> set:
    """Institutions from the profile's latest two years."""
    years = [y for a in profile["affiliations"] for y in a["years"]]
    if not years:
        return set()
    return {a["institution"]["id"] for a in profile["affiliations"] if max(a["years"], default=0) >= max(years) - 1}


def is_relevant(profile: dict) -> bool:
    return any(short_id(t["field"]["id"]) in RELEVANT_FIELDS for t in profile["topics"][:3])


def describe(profile: dict) -> str:
    places = sorted(profile["affiliations"], key=lambda a: -max(a["years"], default=0))[:2]
    where = ", ".join(p["institution"]["display_name"] for p in places) or "no institution"
    return f"{short_id(profile['id'])} ({profile['works_count']} works; {where})"


def identify(row: dict, profiles: list, staff: list) -> dict:
    """Fill in one person's IDs, confidence and evidence."""
    if row["confidence"] == "confirmed":
        return row
    key = name_key(row["name"])
    papers = [s for s in staff if name_key(s["name"]) == key and s["author_id"]]
    direct = {s["author_id"] for s in papers}
    named = [p for p in profiles if name_key(p["display_name"]) == key]
    orcids = {p["orcid"] for p in named if short_id(p["id"]) in direct and p["orcid"]}
    high = direct | {short_id(p["id"]) for p in named if p["orcid"] in orcids}

    others = [p for p in named if short_id(p["id"]) not in high and is_relevant(p)]
    if high:
        places = set().union(*(recent_places(p) for p in named if short_id(p["id"]) in high))
        others = [p for p in others if recent_places(p) & places]
        confidence = "high"
        evidence = f"{len(papers)} paper(s) list FirstPrinciples, e.g. {papers[0]['title']}"
    elif len(named) == 1 and others:
        confidence, evidence = "medium", "Only profile with this name; no paper lists FirstPrinciples"
    else:
        confidence = "low"
        evidence = f"{len(named)} profiles share this name; no paper lists FirstPrinciples"
    return {**row, "openalex_author_id": "|".join(sorted(high)), "confidence": confidence,
            "to_confirm": "; ".join(describe(p) for p in others), "evidence": evidence}


def unlisted_staff(rows: list, staff: list) -> list[str]:
    """Names on FirstPrinciples papers that are missing from our list."""
    listed = {name_key(r["name"]) for r in rows}
    names = {}
    for s in staff:
        key = name_key(s["name"])
        if key not in listed and ("," not in s["name"] or key not in names):
            names[key] = s["name"]
    return sorted(names.values())


def coauthors(client, rows: list) -> dict:
    """Map each co-author's ID to the papers they share with trusted FirstPrinciples people."""
    trusted = [r for r in rows if r["confidence"] in TRUSTED and r["openalex_author_id"]]
    own_ids = {i for r in trusted for i in r["openalex_author_id"].split("|")}
    own_names = {name_key(r["name"]) for r in rows}
    found = {}
    for row in trusted:
        for author_id in row["openalex_author_id"].split("|"):
            works = fetch_all(client, f"author.id:{author_id}",
                              "id,doi,title,publication_date,primary_topic,authorships")
            for work in works:
                if len(work["authorships"]) > config.MAX_AUTHORS:
                    continue
                topic = work["primary_topic"]
                if author_id in MIXED_PROFILES and not (
                        topic and short_id(topic["field"]["id"]) in RELEVANT_FIELDS):
                    continue
                for authorship in work["authorships"]:
                    other = short_id(authorship["author"]["id"])
                    if not other or other in own_ids or name_key(authorship["raw_author_name"]) in own_names:
                        continue
                    entry = found.setdefault(other, {"name": authorship["author"]["display_name"], "papers": {}})
                    entry["papers"][row["name"], work["title"]] = {
                        "fp_person": row["name"], "title": work["title"],
                        "date": work["publication_date"], "url": work["doi"] or work["id"]}
    return {i: {"name": e["name"], "papers": sorted(e["papers"].values(), key=lambda p: p["date"], reverse=True)}
            for i, e in found.items()}


def target_routes(client, shared: dict, targets: list) -> list[dict]:
    """Co-authors whose latest known institution is one of our targets."""
    by_id = {}
    for t in targets:
        for column in ("parent_openalex_id", "openalex_id"):  # an institute wins over its parent
            if t[column] and (column == "openalex_id" or t[column] not in by_id):
                by_id[t[column]] = t["institution"]
    ids, routes = sorted(shared), []
    for start in range(0, len(ids), 100):
        authors = fetch_all(client, "ids.openalex:" + "|".join(ids[start:start + 100]),
                            "id,display_name,last_known_institutions", entity="authors")
        for author in authors:
            places = {by_id[i] for inst in author["last_known_institutions"] or []
                      for i in map(short_id, inst["lineage"]) if i in by_id}
            if places and short_id(author["id"]) in shared:
                routes.append({"author_id": short_id(author["id"]), "name": author["display_name"],
                               "institutions": sorted(places), "papers": shared[short_id(author["id"])]["papers"]})
    return sorted(routes, key=lambda r: r["name"])


def read_people(path: Path = PEOPLE_PATH) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def write_people(rows: list, path: Path = PEOPLE_PATH) -> None:
    fields = [f for f in rows[0] if f not in ADDED_COLUMNS] + ADDED_COLUMNS
    temp = path.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fields, restval="", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(temp, path)


def run(client, targets: list, path: Path = PEOPLE_PATH) -> dict:
    staff = staff_papers(client)
    rows = []
    for row in read_people(path):
        profiles = [] if row["confidence"] == "confirmed" else client.get_json(API + "authors", {
            "search": row["name"], "per_page": 100,
            "select": "id,display_name,orcid,works_count,affiliations,topics"})["results"]
        rows.append(identify(row, profiles, staff))
    write_people(rows, path)
    shared = coauthors(client, rows)
    return {"people": rows, "unlisted": unlisted_staff(rows, staff), "coauthors": shared,
            "routes": target_routes(client, shared, targets)}
