"""Recent arXiv papers with an author at a target institution.

arXiv doesn't give affiliations, so each paper is matched to OpenAlex, which takes
a few days to pick up new ones. The 7-day window ends on the latest day OpenAlex
has caught up with. Only metadata is used, never PDFs or full text.
"""

import xml.etree.ElementTree as ET
from collections import Counter
from datetime import date, timedelta

from scanner import config
from scanner.fp_people import name_key
from scanner.http_cache import FetchError
from scanner.institutions import normalize
from scanner.market_map import is_here
from scanner.openalex import API, short_id

ARXIV_URL = "https://export.arxiv.org/api/query"
ATOM = "{http://www.w3.org/2005/Atom}"
ARXIV = "{http://arxiv.org/schemas/atom}"
SEARCH = "{http://a9.com/-/spec/opensearch/1.1/}"
PAGE_SIZE = 200
DOI_PREFIX = "10.48550/arxiv."
WORK_FIELDS = "id,doi,ids,title,primary_topic,authorships"


def clean(text: str | None) -> str:
    return " ".join((text or "").split())


def parse_feed(xml: str) -> tuple[int, list[dict]]:
    """Return arXiv's total result count and the papers on this page."""
    root = ET.fromstring(xml)
    papers = []
    for entry in root.findall(ATOM + "entry"):
        arxiv_id = entry.findtext(ATOM + "id").split("/abs/")[1]
        arxiv_id = arxiv_id.rsplit("v", 1)[0]  # old-style IDs such as math/0601001v2 work too
        categories = [c.get("term") for c in entry.findall(ATOM + "category")]
        primary = entry.find(ARXIV + "primary_category").get("term")
        wanted = [c for c in [primary, *categories] if c in config.ARXIV_CATEGORIES]
        papers.append({
            "arxiv_id": arxiv_id,
            "url": f"https://arxiv.org/abs/{arxiv_id}",
            "title": clean(entry.findtext(ATOM + "title")),
            "abstract": clean(entry.findtext(ATOM + "summary")),
            "comments": clean(entry.findtext(ARXIV + "comment")),
            "authors": [clean(a.findtext(ATOM + "name")) for a in entry.findall(ATOM + "author")],
            "categories": categories,
            "primary_category": primary,
            "scored_category": wanted[0] if wanted else "",
            "submitted": entry.findtext(ATOM + "published")[:10],
        })
    return int(root.findtext(SEARCH + "totalResults")), papers


def pull_arxiv(client, start: date, end: date) -> list[dict]:
    """All papers first submitted from start to end, inclusive, in our categories."""
    categories = " OR ".join(f"cat:{c}" for c in config.ARXIV_CATEGORIES)
    query = f"({categories}) AND submittedDate:[{start:%Y%m%d}0000 TO {end:%Y%m%d}2359]"
    papers, offset, total = {}, 0, None
    while total is None or offset < total:
        params = {"search_query": query, "start": offset, "max_results": PAGE_SIZE,
                  "sortBy": "submittedDate", "sortOrder": "descending"}
        for _ in range(3):
            total, page = parse_feed(client.get_text(ARXIV_URL, params))
            if page or offset >= total:
                break
            client.forget(ARXIV_URL, params)  # arXiv sometimes returns an empty page by mistake
        else:
            raise FetchError("arXiv kept returning an empty page. Run again later.")
        papers.update((p["arxiv_id"], p) for p in page)
        offset += PAGE_SIZE
    return list(papers.values())


def arxiv_id_of(work: dict) -> str:
    """Once a paper is in a journal, its main DOI is the journal's, so try the arXiv ID first."""
    link = (work["ids"].get("arxiv") or "").lower()
    if "/abs/" in link:
        return link.split("/abs/")[1]
    return (work["doi"] or "").lower().partition(DOI_PREFIX)[2]


def match_by_doi(client, papers: list) -> None:
    """Attach each paper's OpenAlex record as paper["work"], or None."""
    ids = sorted(p["arxiv_id"] for p in papers)
    works = {}
    for start in range(0, len(ids), 100):
        data = client.get_json(API + "works", {
            "filter": "doi:" + "|".join(DOI_PREFIX + i for i in ids[start:start + 100]),
            "select": WORK_FIELDS, "per_page": 100})
        for work in data["results"]:
            works[arxiv_id_of(work)] = work
    for paper in papers:
        paper["work"] = works.get(paper["arxiv_id"].lower())
        paper["match_method"] = "arXiv DOI" if paper["work"] else ""


def match_by_title(client, paper: dict) -> None:
    """Fall back to an exact title. At least one author must match too."""
    title = normalize(paper["title"])
    if not title:
        return
    data = client.get_json(API + "works", {
        "filter": f"title.search:{title}", "select": WORK_FIELDS, "per_page": 25})
    names = {name_key(a) for a in paper["authors"]}
    for work in data["results"]:
        if normalize(work["title"] or "") == title and names & {
                name_key(a["raw_author_name"]) for a in work["authorships"]}:
            paper["work"], paper["match_method"] = work, "exact title"
            return


def daily_match_rates(papers: list) -> dict[date, tuple[int, int]]:
    """For each submission day: papers found in OpenAlex, and papers in total."""
    total, found = Counter(), Counter()
    for paper in papers:
        day = date.fromisoformat(paper["submitted"])
        total[day] += 1
        found[day] += paper["work"] is not None
    return {day: (found[day], total[day]) for day in sorted(total)}


def choose_window(rates: dict, as_of: date) -> tuple[date, date]:
    """The latest 7 days that OpenAlex has nearly finished adding."""
    for back in range(0, config.PAPER_DAYS + 1):
        end = as_of - timedelta(days=back)
        found, total = rates.get(end, (0, 0))
        if total and found / total >= config.MIN_MATCH_RATE:
            break
    return end - timedelta(days=config.PAPER_DAYS - 1), end


def people_at_targets(paper: dict, targets: list) -> list[dict]:
    """Authors who list a target institution on this paper."""
    people = []
    for authorship in paper["work"]["authorships"]:
        places = []
        for target in targets:
            excluded = set(config.EXCLUDED_UNITS.get(target["institution"], {}))
            terms = [t for t in target["affiliation_search"].split("|") if t]
            ids = {target["openalex_id"]} if target["openalex_id"] else set()
            if target["score_on"] == "parent":
                ids.add(target["parent_openalex_id"])
            if any(is_here(authorship, i, [], excluded) for i in ids) or (
                    terms and is_here(authorship, target["parent_openalex_id"], terms, set())):
                places.append(target["institution"])
        if places:
            people.append({"author_id": short_id(authorship["author"]["id"]),
                           "name": authorship["author"]["display_name"] or authorship["raw_author_name"],
                           "institutions": places})
    return people


def keep_target_papers(client, papers: list, targets: list) -> tuple[list, dict]:
    """Return papers with a target author, plus counts of what was dropped and why."""
    small = [p for p in papers if len(p["authors"]) <= config.MAX_AUTHORS]
    for paper in small:
        if paper["work"] is None:
            match_by_title(client, paper)
    matched = [p for p in small if p["work"]]
    located = [p for p in matched if any(a["institutions"] for a in p["work"]["authorships"])]
    kept = []
    for paper in located:
        people = people_at_targets(paper, targets)
        if people:
            kept.append({**paper, "people": people})
    return kept, {
        "submitted in the window": len(papers),
        "dropped, over 15 authors": len(papers) - len(small),
        "dropped, not in OpenAlex yet": len(small) - len(matched),
        "dropped, no institution listed": len(matched) - len(located),
        "dropped, no target institution": len(located) - len(kept),
        "kept": len(kept)}


def only_at(papers: list, names: set) -> list[dict]:
    """Keep papers, people and institution names for these targets only."""
    kept = []
    for paper in papers:
        people = [{**p, "institutions": [i for i in p["institutions"] if i in names]}
                  for p in paper["people"] if names & set(p["institutions"])]
        if people:
            kept.append({**paper, "people": people})
    return kept


def run(client, targets: list, windows) -> dict:
    """The latest 7 days. These are the papers the trigger feed uses."""
    first = windows.as_of - timedelta(days=2 * config.PAPER_DAYS - 1)
    pulled = pull_arxiv(client, first, windows.as_of)
    match_by_doi(client, pulled)
    rates = daily_match_rates(pulled)
    start, end = choose_window(rates, windows.as_of)
    in_window = [p for p in pulled if start.isoformat() <= p["submitted"] <= end.isoformat()]
    kept, counts = keep_target_papers(client, in_window, targets)
    return {"start": start, "end": end, "rates": rates, "papers": kept, "counts": counts}


def add_older(client, targets: list, recent: dict, wanted: int) -> tuple[list, date]:
    """Go back a week at a time until there are enough papers. Returns them and the first day covered."""
    papers, start = list(recent["papers"]), recent["start"]
    for _ in range(config.HOOK_MAX_WEEKS):
        if len(papers) >= wanted:
            break
        end, start = start - timedelta(days=1), start - timedelta(days=7)
        pulled = pull_arxiv(client, start, end)
        match_by_doi(client, pulled)
        kept, counts = keep_target_papers(client, pulled, targets)
        papers += kept
        print(f"  {start} to {end}: kept {len(kept)} of {counts['submitted in the window']}, "
              f"{len(papers)} so far", flush=True)
    return papers, start
