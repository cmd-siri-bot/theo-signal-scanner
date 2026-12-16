"""Account and person scores, with every component kept so a score can be explained.

A missing input is left blank, not counted as zero. Account scores are rescaled
to the points that could be measured, and both versions are shown.
"""

import csv
import math
import re
from collections import Counter

from scanner import config
from scanner.hooks import FIELDS
from scanner.institutions import normalize
from scanner.market_map import ALL_SUBFIELDS
from scanner.openalex import fetch_all, short_id

CONFERENCE = re.compile(r"\bConference:")  # NSF puts this in the title of every conference grant
EXPAND = re.compile(r"department|division|theory group|thematic program", re.IGNORECASE)


def counts_for_score(trigger: dict) -> bool:
    return trigger["scope"] == "own" and not CONFERENCE.search(trigger["title"])


AI_IN_WORK = ("lean", "ai", "lean and ai")


def total_row(entry: dict) -> dict:
    return next(r for r in entry["rows"] if r["subfield"] == ALL_SUBFIELDS)


def score_accounts(targets: list, entries: list, funding: dict, routes: list) -> list[dict]:
    """Return accounts ranked by rescaled score."""
    weights = config.ACCOUNT_WEIGHTS
    scored = {e["institution"]: e for e in entries if e["scored"]}
    people = {name: total_row(e)["active_authors"] for name, e in scored.items()}
    shares = {name: e["ai"]["ai_share"] for name, e in scored.items()
              if e["ai"]["ai_share"] != "" and not e["ai"]["small_sample"]}
    grants = Counter(t["institution"] for t in funding["triggers"] if counts_for_score(t))
    most_people, best_share, most_grants = (max(v, default=0) for v in (
        people.values(), shares.values(), grants.values()))

    accounts = []
    for target in targets:
        name, notes = target["institution"], []
        covered = not funding["coverage"][name].startswith("none")
        if not covered:
            notes.append(f"Grants not scored ({funding['coverage'][name]})")
        if name not in shares:
            notes.append(f"AI interest not scored: fewer than {config.MIN_ABSTRACTS} abstracts")
        warm = [r for r in routes if name in r["institutions"]]
        points = {
            "research_density": weights["research_density"] * math.log1p(people[name]) / math.log1p(most_people)
            if most_people else 0,
            "grants": (weights["grants"] * grants[name] / most_grants if most_grants else 0) if covered else None,
            "ai_interest": (weights["ai_interest"] * shares[name] / best_share if best_share else 0)
            if name in shares else None,
            "warm_routes": min(weights["warm_routes"], 5 * len(warm)),
            "location": config.LOCATION_POINTS[target["country"]],
            "room_to_expand": weights["room_to_expand"]
            if target["type"] in ("institute", "university") or EXPAND.search(target["notes"]) else 0,
        }
        raw = sum(p for p in points.values() if p is not None)
        available = sum(weights[k] for k, p in points.items() if p is not None)
        accounts.append({
            "institution": name, "country": target["country"], "type": target["type"],
            "points": {k: None if p is None else round(p, 1) for k, p in points.items()},
            "raw_points": round(raw, 1), "points_available": available,
            "account_score": round(100 * raw / available, 1), "grants_counted": grants[name] if covered else None,
            "competing_program": target["competing_program"], "notes": "; ".join(notes)})
    accounts.sort(key=lambda a: (-a["account_score"], a["institution"]))
    for rank, account in enumerate(accounts, start=1):
        account["rank"] = rank
    return accounts


def on_topic(paper: dict) -> bool:
    return (paper["arxiv_id"] not in config.OFF_TOPIC_PAPERS
            and not paper["primary_category"].startswith(config.APPLIED_CATEGORIES))


def same_name(name: str) -> frozenset:
    """Ignore initials, so "Jesse D Thaler" matches "Jesse Thaler"."""
    return frozenset(word for word in normalize(name).split() if len(word) > 1)


def listed_places(paper: dict, author_id: str) -> list[str]:
    """Every institution OpenAlex gives this author on this paper, not only our targets."""
    return [i["display_name"] for a in paper["work"]["authorships"]
            if short_id(a["author"]["id"]) == author_id for i in a["institutions"]]


def gather_people(papers: list, hook_rows: list) -> list[dict]:
    """One record per person. Profiles that share a name and an institution are joined."""
    hooks = {r["arxiv_id"]: r for r in hook_rows}
    people: list[dict] = []
    by_name: dict[str, list] = {}
    for paper in papers:
        for found in paper["people"]:
            same = by_name.setdefault(normalize(found["name"]) or found["author_id"], [])
            person = next((p for p in same if found["author_id"] in p["author_ids"]
                           or p["institutions"] & set(found["institutions"])), None)
            if person is None:
                person = {"name": found["name"], "author_ids": set(), "institutions": set(), "papers": {}, "places": {}}
                same.append(person)
                people.append(person)
            person["author_ids"].add(found["author_id"])
            person["institutions"] |= set(found["institutions"])
            person["places"].update(dict.fromkeys(listed_places(paper, found["author_id"])))
            person["papers"][paper["arxiv_id"]] = {**paper, **hooks.get(paper["arxiv_id"], dict.fromkeys(FIELDS))}
    for person in people:
        person["papers"] = list(person["papers"].values())
        person["author_ids"] = sorted(i for i in person["author_ids"] if i)
    return people


def likely_role(first_year: int | None, works: int, this_year: int) -> str:
    """An estimate. OpenAlex's yearly counts go back about 10 years and can merge or split people."""
    if first_year is None:
        return "unclear"
    years = this_year - first_year
    if years >= 10:
        return "likely PI" if works >= 30 else "unclear"
    return "likely postdoc" if years >= 3 else "unclear"


def add_history(client, people: list, windows) -> None:
    """Add each person's total works, first year seen, estimated role and recent papers."""
    ids = sorted({i for p in people for i in p["author_ids"]})
    profiles, recent = {}, {}
    for start in range(0, len(ids), 100):
        batch = "|".join(ids[start:start + 100])
        for author in fetch_all(client, "ids.openalex:" + batch, "id,works_count,counts_by_year", "authors"):
            years = [y["year"] for y in author["counts_by_year"] if y["works_count"]]
            profiles[short_id(author["id"])] = (author["works_count"], min(years, default=None))
        works = fetch_all(client, f"authorships.author.id:{batch},from_publication_date:{windows.active_start},"
                                  f"to_publication_date:{windows.as_of},type:{'|'.join(config.RESEARCH_TYPES)}",
                          "id,title,authorships")
        for work in works:
            for authorship in work["authorships"]:
                recent.setdefault(short_id(authorship["author"]["id"]), set()).add(
                    normalize(work["title"] or "") or work["id"])
    for person in people:
        found = [profiles[i] for i in person["author_ids"] if i in profiles]
        person["works_count"] = sum(f[0] for f in found) if found else None
        person["first_year"] = min((f[1] for f in found if f[1]), default=None)
        person["role"] = likely_role(person["first_year"], person["works_count"] or 0, windows.as_of.year)
        person["recent_works"] = len(set().union(*(recent.get(i, set()) for i in person["author_ids"])))


def grants_for(person: dict, triggers: list, people: list) -> list[dict]:
    """Grants led or co-led by this person: same name and institution, and nobody else here shares the name."""
    key = same_name(person["name"])
    if len(key) < 2:
        return []  # one word is too little to match on
    found = [t for t in triggers if t["institution"] in person["institutions"]
             and key in {same_name(n) for n in (t["person"], *t["co_investigators"].split(";"))}]
    twins = [p for p in people if p is not person and same_name(p["name"]) == key
             and p["institutions"] & person["institutions"]]
    return [] if twins else found


def read_ai_papers(path=config.ROOT / "data" / "ai_workflow_papers.csv") -> list[dict]:
    """Papers whose AI mention was checked by reading the title, abstract and comments.

    Groups: lean, ai, or both = it did part of the work; responds = builds on an AI lab's result;
    other = machine learning is the subject or an ordinary method.
    """
    with path.open(encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def score_people(people: list, accounts: list, coauthors: dict, triggers: list, ai_papers: list) -> list[dict]:
    """Return people ranked by score, with anyone who has a recent grant first."""
    weights = config.PERSON_WEIGHTS
    groups = {p["arxiv_id"]: p["group"] for p in ai_papers}
    account_scores = {a["institution"]: a["account_score"] for a in accounts}
    for person in people:
        best = max(person["institutions"], key=lambda i: (account_scores[i], i))
        paper = max(person["papers"], key=lambda p: (
            -1 if p["heavy_calc"] is None else p["heavy_calc"], p["submitted"], p["arxiv_id"]))
        shared = [p for i in person["author_ids"] for p in coauthors.get(i, {"papers": []})["papers"]]
        person["institution"], person["paper"] = best, paper
        person["warm_route"] = max(shared, key=lambda p: p["date"], default=None)
        person["grants"] = grants_for(person, triggers, people)
        person["why_now"] = any(g["why_now"] and not CONFERENCE.search(g["title"]) for g in person["grants"])
        person["ai_papers"] = [p for p in person["papers"] if groups.get(p["arxiv_id"]) in AI_IN_WORK]
        person["ai_unchecked"] = any(p["mentions_ai_or_formal"] and p["arxiv_id"] not in groups
                                     for p in person["papers"])
        person["points"] = {
            "account": round(weights["account"] * account_scores[best] / 100, 1),
            "subfield": config.CATEGORY_POINTS.get(paper["scored_category"], 0),
            "heavy_calc": None if paper["heavy_calc"] is None else 5 * paper["heavy_calc"],
            "decision_role": config.ROLE_POINTS[person["role"]],
            "warm_route": weights["warm_route"] if shared else 0,
            "uses_ai": weights["uses_ai"] if person["ai_papers"] else 0,
            "active_lately": weights["active_lately"] if person["recent_works"] >= 2 else 0,
        }
        person["person_score"] = round(sum(p or 0 for p in person["points"].values()), 1)
    return sorted(people, key=lambda p: (not p["why_now"], -p["person_score"], p["name"]))


def choose_cards(ranked: list) -> list[dict]:
    """The highest-ranked people, with a limit per account."""
    taken, chosen = Counter(), []
    for rank, person in enumerate(ranked, start=1):
        person["overall_rank"] = rank
        if len(chosen) < config.CARDS and taken[person["institution"]] < config.CARDS_PER_ACCOUNT:
            taken[person["institution"]] += 1
            chosen.append(person)
    return chosen


def choose_discovery(ranked: list, skip: list, places: dict, size: int = 15) -> list[dict]:
    """Spread people evenly across subfield, career stage and kind of institution."""
    left = [p for p in ranked if p not in skip]
    chosen, seen = [], Counter()
    while left and len(chosen) < size:
        def traits(person):
            return (("field", person["paper"]["scored_category"]), ("role", person["role"]),
                    ("place", places[person["institution"]]), ("institution", person["institution"]),
                    ("paper", person["paper"]["arxiv_id"]))
        pick = min(left, key=lambda p: (sum(seen[t] for t in traits(p)), not p["ai_papers"],
                                        -p["person_score"], p["name"]))
        seen.update(traits(pick))
        left.remove(pick)
        chosen.append(pick)
    return chosen
