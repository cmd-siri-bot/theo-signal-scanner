"""Count active researchers and papers by institution and subfield.

Scored counts use research papers with 15 or fewer authors. One large experiment
can list hundreds of people, so all-sizes counts are shown beside them.
"""

from urllib.parse import quote

from scanner import config
from scanner.institutions import normalize
from scanner.openalex import fetch_all, short_id

SELECT = "id,doi,title,type,publication_date,primary_topic,authorships,abstract_inverted_index"
ALL_SUBFIELDS = "All seven subfields"
QUANTUM_INFORMATION = "Quantum information (two topics, already counted above)"


def abstract_text(work: dict) -> str:
    """Rebuild an abstract from OpenAlex's word-position index."""
    index = work.get("abstract_inverted_index") or {}
    placed = sorted((position, word) for word, positions in index.items() for position in positions)
    return " ".join(word for _, word in placed)


def mentions_ai(work: dict) -> bool:
    text = f"{work['title'] or ''} {abstract_text(work)}"
    return any(pattern.search(text) for pattern in config.AI_PATTERNS)


def is_here(authorship: dict, openalex_id: str, terms: list, excluded: set) -> bool:
    """True if the author lists the institution, or one of its units, on this paper."""
    if terms:
        texts = [f" {normalize(s)} " for s in authorship["raw_affiliation_strings"]]
        if not any(f" {normalize(t)} " in text for t in terms for text in texts):
            return False
    return any(openalex_id in map(short_id, inst["lineage"])
               for inst in authorship["institutions"] if short_id(inst["id"]) not in excluded)


def works_filter(windows, openalex_id: str) -> str:
    return (f"from_publication_date:{windows.market_start},to_publication_date:{windows.as_of},"
            f"type:{'|'.join(config.RESEARCH_TYPES)},"
            f"primary_topic.subfield.id:{'|'.join(config.SUBFIELDS)},"
            f"authorships.institutions.lineage:{openalex_id}")


def tag_works(works: list, openalex_id: str, terms=(), excluded=frozenset()) -> list[dict]:
    """Reduce each paper to what the counts need. Papers with no author here are dropped."""
    tagged = {}
    for work in works:
        here = {}
        for authorship in work["authorships"]:
            if is_here(authorship, openalex_id, list(terms), set(excluded)):
                author_id = short_id(authorship["author"]["id"])
                here[author_id or normalize(authorship["raw_author_name"])] = authorship["raw_author_name"]
        if not here:
            continue
        # A preprint and its journal version can be separate records with one title.
        key = normalize(work["title"] or "") or work["id"]
        paper = tagged.setdefault(key, {
            "title": work["title"], "url": work["doi"] or work["id"], "date": work["publication_date"],
            "subfield": short_id(work["primary_topic"]["subfield"]["id"]),
            "topic": short_id(work["primary_topic"]["id"]),
            "topic_name": work["primary_topic"].get("display_name", ""),
            "small": len(work["authorships"]) <= config.MAX_AUTHORS,
            "has_abstract": bool(work["abstract_inverted_index"]), "ai": mentions_ai(work), "authors": {}})
        paper["authors"].update(here)
    return list(tagged.values())


def count_row(papers: list) -> dict:
    small = [p for p in papers if p["small"]]
    authors = {a for p in small for a in p["authors"]}
    return {
        "active_authors": len(authors),
        "works": len(small),
        "works_per_author": round(len(small) / len(authors), 2) if authors else "",
        "active_authors_all_sizes": len({a for p in papers for a in p["authors"]}),
        "works_all_sizes": len(papers),
    }


def count_rows(papers: list) -> list[dict]:
    """One row per subfield, then a total, then the quantum information subset."""
    groups = [(name, [p for p in papers if p["subfield"] == i]) for i, name in config.SUBFIELDS.items()]
    groups.append((ALL_SUBFIELDS, papers))
    groups.append((QUANTUM_INFORMATION, [p for p in papers if p["topic"] in config.QUANTUM_TOPICS]))
    return [{"subfield": name, **count_row(group)} for name, group in groups]


def ai_interest(papers: list) -> dict:
    readable = [p for p in papers if p["small"] and p["has_abstract"]]
    matches = sum(p["ai"] for p in readable)
    return {"ai_works": matches, "abstracts": len(readable),
            "ai_share": round(matches / len(readable), 3) if readable else "",
            "small_sample": len(readable) < config.MIN_ABSTRACTS}


def map_target(client, target: dict, windows) -> list[dict]:
    """Return one entry per scope: the institution itself, its parent, and any named unit."""
    name, own_id, parent_id = target["institution"], target["openalex_id"], target["parent_openalex_id"]
    terms = [t for t in target["affiliation_search"].split("|") if t]
    excluded = config.EXCLUDED_UNITS.get(name, {})

    scopes = []
    if own_id:
        scopes.append(("own", name, own_id, (), excluded))
    elif terms:
        scopes.append(("own", name, parent_id, terms, {}))
    if parent_id:
        scopes.append(("parent", target["parent_institution"], parent_id, (), {}))
    for unit_id, unit_name in config.SHOWN_UNITS.get(name, {}).items():
        scopes.append(("unit", unit_name, unit_id, (), {}))

    entries = []
    for scope, label, openalex_id, scope_terms, skipped in scopes:
        filter_text = works_filter(windows, openalex_id)
        works = fetch_all(client, filter_text, SELECT)
        papers = tag_works(works, openalex_id, scope_terms, skipped)
        notes = [f"Excludes {unit}" for unit in skipped.values()]
        if scope == "unit":
            notes.append("A shared institute, so some of its authors are at other universities")
        if scope_terms:
            notes.append("Found by affiliation text; the source link shows the whole parent university")
        entries.append({
            "institution": name, "scope": scope, "counted_at": label, "scored": scope == target["score_on"],
            "records": len(works), "papers": papers, "rows": count_rows(papers), "ai": ai_interest(papers),
            "source_url": "https://openalex.org/works?filter=" + quote(filter_text, safe=":,"),
            "notes": "; ".join(notes)})
    return entries


def run(client, targets: list, windows) -> list[dict]:
    return [entry for target in targets for entry in map_target(client, target, windows)]
