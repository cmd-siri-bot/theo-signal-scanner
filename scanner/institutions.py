"""Match each target institution to its ROR and OpenAlex records.

Results are written back to data/targets.csv. Set match_confidence to
"confirmed" on a row to stop later runs from changing it.
"""

import csv
import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from scanner import config
from scanner.http_cache import FetchError

ROR_URL = "https://api.ror.org/v2/organizations"
OPENALEX_URL = "https://api.openalex.org/institutions/ror:"
TARGETS_PATH = config.DATA_DIR / "targets.csv"
ADDED_COLUMNS = ["openalex_id", "parent_openalex_id", "affiliation_search", "score_on", "match_confidence", "match_notes"]

# Targets whose name in targets.csv is not the name to look up. Accounts are scored on
# their own works unless score_on is "parent"; both sets of numbers are always shown.
LOOKUP = {
    "SLMath (Simons Laufer Mathematical Sciences Institute)": {
        "name": "Mathematical Sciences Research Institute",
        "note": "ROR still uses SLMath's old name, Mathematical Sciences Research Institute",
    },
    "Université de Montréal (CRM)": {
        "name": "Centre de recherches mathématiques",
        "parent": "Université de Montréal",
        "score_on": "parent",
    },
    "University of British Columbia (PIMS)": {
        "name": "Pacific Institute for the Mathematical Sciences",
        "parent": "University of British Columbia",
        "score_on": "parent",
        "note": "PIMS spans several universities; UBC is its host here",
    },
}

# Institutes with no ROR record. Full names only: "IPAM" and "ICERM" on their own
# mostly match unrelated institutes in Brazil, Portugal and Italy.
AFFILIATION_SEARCH = {
    "IPAM": ["Institute for Pure and Applied Mathematics"],
    "ICERM": ["Institute for Computational and Experimental Research in Mathematics", "ICERM, Brown University"],
}


@dataclass(frozen=True)
class Match:
    ror_id: str = ""
    name: str = ""
    confidence: str = "none"
    note: str = ""
    parents: tuple = ()


def normalize(name: str) -> str:
    """Lowercase, without accents or punctuation."""
    plain = unicodedata.normalize("NFKD", name)
    plain = "".join(c for c in plain if not unicodedata.combining(c))
    return " ".join(re.findall(r"[a-z0-9]+", plain.lower()))


def display_name(org: dict) -> str:
    return next(n["value"] for n in org["names"] if "ror_display" in n["types"])


def pick_match(items: list, name: str, country: str) -> Match:
    """Choose a ROR record from the affiliation matcher's results.

    The matcher's "chosen" flag is not enough alone: it picks nothing for
    Princeton, and ranks the University of California System above its campuses.
    """
    def is_candidate(org):
        countries = {loc["geonames_details"]["country_code"] for loc in org["locations"]}
        return org["status"] == "active" and country in countries

    local = [i for i in items if is_candidate(i["organization"])]
    exact = [i for i in local
             if normalize(name) in {normalize(n["value"]) for n in i["organization"]["names"]}]
    chosen = [i for i in local if i.get("chosen")]

    if len(exact) == 1:
        found, confidence, note = exact[0], "high", ""
    elif len(exact) > 1:
        return Match(note=f"{len(exact)} {country} records share the name {name}")
    elif chosen:
        found, confidence, note = chosen[0], "medium", "ROR's choice, but the name is not an exact match"
    else:
        return Match(note=f"No ROR match for {name}")

    org = found["organization"]
    parents = tuple(r["id"] for r in org.get("relationships", []) if r["type"] == "parent")
    return Match(org["id"], display_name(org), confidence, note, parents)


def find_ror(client, name: str, country: str) -> Match:
    return pick_match(client.get_json(ROR_URL, {"affiliation": name})["items"], name, country)


def find_openalex(client, ror_id: str) -> str:
    """Return the short OpenAlex ID, or blank if OpenAlex has no such institution."""
    if not ror_id:
        return ""
    try:
        record = client.get_json(OPENALEX_URL + ror_id.rsplit("/", 1)[-1], {"select": "id,ror"})
    except FetchError as error:
        if error.status == 404:
            return ""
        raise
    return record["id"].rsplit("/", 1)[-1] if record["ror"] == ror_id else ""


def resolve(client, row: dict) -> dict:
    """Return the row with its IDs, confidence and notes filled in."""
    if row.get("match_confidence") == "confirmed":
        return row
    target, country = row["institution"], row["country"]
    lookup = LOOKUP.get(target, {})
    notes = [lookup["note"]] if "note" in lookup else []
    parent_name = lookup.get("parent") or row["parent_institution"]
    parent = find_ror(client, parent_name, country) if parent_name else Match()

    if target in AFFILIATION_SEARCH:
        match = Match()
        # Only the parent is certain, so this is never "high".
        confidence = "medium" if parent.confidence == "high" else "none"
        search = "|".join(AFFILIATION_SEARCH[target])
        notes.append("No ROR record; found by affiliation text at the parent institution")
    else:
        name = lookup.get("name") or re.sub(r"\s*\([^)]*\)", "", target)
        match = find_ror(client, name, country)
        confidence = match.confidence
        search = ""
        notes.append(match.note)

    if parent_name:
        if parent.confidence != "high":
            notes.append(f"Parent match is {parent.confidence}: {parent.note}")
        elif match.ror_id and parent.ror_id not in match.parents:
            notes.append("ROR does not list this parent")

    openalex_id = find_openalex(client, match.ror_id)
    parent_openalex_id = find_openalex(client, parent.ror_id)
    if match.ror_id and not openalex_id:
        notes.append("Not in OpenAlex")
    if parent.ror_id and not parent_openalex_id:
        notes.append("Parent not in OpenAlex")

    return {
        **row,
        "ror_id": match.ror_id,
        "parent_institution": parent_name,
        "parent_ror_id": parent.ror_id,
        "openalex_id": openalex_id,
        "parent_openalex_id": parent_openalex_id,
        "affiliation_search": search,
        "score_on": lookup.get("score_on", "own"),
        "match_confidence": confidence,
        "match_notes": "; ".join(n for n in notes if n),
    }


def read_targets(path: Path = TARGETS_PATH) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def write_targets(rows: list[dict], path: Path = TARGETS_PATH) -> None:
    fields = [f for f in rows[0] if f not in ADDED_COLUMNS] + ADDED_COLUMNS
    temp = path.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fields, restval="", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(temp, path)


def run(client, path: Path = TARGETS_PATH) -> list[dict]:
    """Match every target. All 25 are needed even in a pilot, for the review table."""
    rows = [resolve(client, row) for row in read_targets(path)]
    write_targets(rows, path)
    return rows
