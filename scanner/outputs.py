"""Build the five tabs, plus the hand-checked AI and lab tabs, and save them as one workbook plus a CSV each."""

import csv
import re
from collections import Counter

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from scanner import config, labs
from scanner.institutions import normalize
from scanner.market_map import ALL_SUBFIELDS
from scanner.scoring import CONFERENCE, choose_cards, choose_discovery, counts_for_score, read_ai_papers, total_row

PERIMETER = "Perimeter Institute for Theoretical Physics"
AUTHOR_PAGE = "https://openalex.org/"
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")  # Excel rejects these


def market_rows(accounts: list, entries: list) -> list[dict]:
    by_name = {a["institution"]: a for a in accounts}
    rows = []
    for entry in sorted(entries, key=lambda e: (by_name[e["institution"]]["rank"], not e["scored"])):
        account, scored = by_name[entry["institution"]], entry["scored"]
        notes = [entry["notes"], account["notes"] if scored else "Shown for context, so it has no rank or score"]
        for row in entry["rows"]:
            rows.append({
                "account_rank": account["rank"] if scored else None, "institution": entry["institution"],
                "country": account["country"], "type": account["type"], "counted_at": entry["counted_at"],
                "subfield": row["subfield"], "active_authors": row["active_authors"], "works": row["works"],
                "works_per_author": row["works_per_author"],
                "active_authors_all_sizes": row["active_authors_all_sizes"], "works_all_sizes": row["works_all_sizes"],
                "ai_share": entry["ai"]["ai_share"], "account_score": account["account_score"] if scored else None,
                "raw_points": account["raw_points"] if scored else None,
                "points_available": account["points_available"] if scored else None,
                **{f"pts_{k}": v if scored else None for k, v in account["points"].items()},
                "competing_program": account["competing_program"], "source_url": entry["source_url"],
                "notes": "; ".join(n for n in (*notes, "No papers, so no works per author"
                                               if not row["active_authors"] else "") if n)})
    return rows


def feed_rows(triggers: list, recent: list) -> list[dict]:
    rows = []
    for t in triggers:
        notes = [t["notes"]]
        if CONFERENCE.search(t["title"]):
            notes.append("Conference grant, so it doesn't count in the account score")
        missing = [label for key, label in (("person", "person"), ("amount", "amount"), ("program", "program"))
                   if not t[key]]
        if missing:
            notes.append("Not given by the source: " + ", ".join(missing))
        rows.append({
            "date": t["date"], "type": t["type"], "institution": t["institution"], "person": t["person"],
            "summary": t["summary"], "amount": t["amount"], "currency": t["currency"], "program": t["program"],
            "start_date": t["start_date"], "end_date": t["end_date"], "why_now_60_days": t["why_now"],
            "ai_for_math": t["ai_for_math"], "counts_in_account_score": t["type"] != labs.AWARD_TYPE and counts_for_score(t),
            "co_investigators": t["co_investigators"], "source_url": t["source_url"],
            "notes": "; ".join(n for n in notes if n)})
    for p in recent:
        rows.append({
            "date": p["submitted"], "type": "New paper",
            "institution": "; ".join(sorted({i for who in p["people"] for i in who["institutions"]})),
            "person": "; ".join(who["name"] for who in p["people"]), "summary": f"New arXiv paper: {p['title']}",
            "program": p["scored_category"], "why_now_60_days": False, "counts_in_account_score": False,
            "source_url": p["url"], "notes": "Program shows the arXiv category. Other grant columns don't apply. "
                                             "Papers don't count as a why-now trigger"})
    return sorted(rows, key=lambda r: (r["date"], r["summary"]), reverse=True)


def shared_home(person: dict) -> list[str] | None:
    """Home institutions, if this person is counted under the account only through a shared unit such as IAIFI."""
    units = [normalize(u) for u in config.SHOWN_UNITS.get(person["institution"], {}).values()]
    shared = [p for p in person["places"] if any(u in normalize(p) for u in units)]
    if not shared or any(normalize(p) in normalize(person["institution"]) for p in person["places"]):
        return None
    return [p for p in person["places"] if p not in shared]


def seat(person: dict) -> str:
    """Where to say this person works."""
    home = shared_home(person)
    return person["institution"] if home is None else "; ".join(home) or "a shared institute"


def person_notes(person: dict) -> str:
    notes = []
    if shared_home(person) is not None:
        notes.append(f"Not based at {person['institution']}: counted there only through a shared institute")
    if len(person["author_ids"]) > 1:
        notes.append(f"Joined {len(person['author_ids'])} OpenAlex profiles with this name and institution")
    if len(person["institutions"]) > 1:
        notes.append("Also at " + "; ".join(sorted(person["institutions"] - {person["institution"]})))
    if person["ai_unchecked"]:
        notes.append("A paper mentions AI but nobody has checked how it was used, so it earns no points yet")
    if person["ai_papers"] and person["paper"] not in person["ai_papers"]:
        other = max(person["ai_papers"], key=lambda p: p["submitted"])
        notes.append(f"AI points come from another paper: {other['title']} {other['url']}")
    if person["role"] == "unclear":
        notes.append("Role is unclear from publication history")
    if not person["warm_route"]:
        notes.append("No warm route found")
    if not person["grants"]:
        notes.append("No grant matched to this person")
    if not person["paper"]["hook"]:
        notes.append(person["paper"].get("notes") or "Paper not sent to Claude, so there is no hook or rating")
    return "; ".join(notes)


def display_name(name: str) -> str:
    """Show "Mann, Robert B." as "Robert B. Mann"."""
    last, comma, first = name.partition(", ")
    return f"{first} {last}" if comma else name


def route_text(route: dict | None) -> str:
    return f"{route['fp_person']}, via \"{route['title']}\" ({route['date'][:4]}) {route['url']}" if route else ""


def card_rows(cards: list) -> list[dict]:
    rows = []
    for rank, p in enumerate(cards, start=1):
        paper = p["paper"]
        rows.append({
            "rank": rank, "overall_rank": p["overall_rank"], "name": p["name"], "institution": seat(p), "account": p["institution"],
            "institutions_on_papers": "; ".join(p["places"]), "likely_role_estimate": p["role"],
            "works_count": p["works_count"], "first_year_seen": p["first_year"],
            "subfield": paper["scored_category"], "paper_title": paper["title"], "arxiv_link": paper["url"],
            "paper_date": paper["submitted"], "hook": paper["hook"], "theo_fit": paper["theo_fit"],
            "theo_fit_reason": paper["theo_fit_reason"], "warm_route": route_text(p["warm_route"]),
            "triggers": "; ".join(f"{g['date']}: {g['summary']} {g['source_url']}" for g in p["grants"]),
            "why_now": p["why_now"], "person_score": p["person_score"],
            **{f"pts_{k}": v for k, v in p["points"].items()},
            "heavy_calc_reason": paper["heavy_calc_reason"], "needs_review": True,
            "source_url": AUTHOR_PAGE + p["author_ids"][0] if p["author_ids"] else paper["url"],
            "notes": person_notes(p)})
    return rows


def reason(person: dict) -> str:
    """Why this person is worth learning from, using only fields already checked elsewhere."""
    stage = {"likely PI": "A likely group leader", "likely postdoc": "A likely postdoc"}.get(
        person["role"], "A researcher (career stage unclear)")
    title = person["paper"]["title"]
    if person["ai_papers"]:
        title = person["ai_papers"][0]["title"]
        ask = "AI or a proof assistant did part of the work, so ask how they checked it and where the tools fail"
    elif (person["paper"]["heavy_calc"] or 0) >= 2:
        ask = "the paper involves substantial calculation, so ask how they check it today"
    elif person["paper"]["theo_fit"] == "literature_mapping":
        ask = "the paper connects many earlier results, so ask how they keep track of the literature"
    else:
        ask = "ask where time goes between a first idea and a finished paper"
    return f"{stage} at {seat(person)}, working in {person['paper']['scored_category']}. On \"{title}\": {ask}."


def discovery_rows(chosen: list, places: dict) -> list[dict]:
    return [{
        "name": p["name"], "institution": seat(p), "account": p["institution"],
        "institutions_on_papers": "; ".join(p["places"]),
        "institution_kind": places[p["institution"]],
        "subfield": p["paper"]["scored_category"], "career_stage_estimate": p["role"], "why_learn_from_them": reason(p),
        "paper_title": p["paper"]["title"], "arxiv_link": p["paper"]["url"], "hook": p["paper"]["hook"],
        "warm_route": route_text(p["warm_route"]), "needs_review": True,
        "source_url": AUTHOR_PAGE + p["author_ids"][0] if p["author_ids"] else p["paper"]["url"],
        "notes": person_notes(p)} for p in chosen]


def brief_rows(target: dict, account: dict, accounts: list, entry: dict, people: list, feed: list,
               routes: list, coverage: str) -> list[dict]:
    """The Perimeter brief, as section, item, detail, source and notes."""
    rows, name, source = [], target["institution"], entry["source_url"]

    def add(section, item, detail, url=source, notes=""):
        rows.append({"section": section, "item": item, "detail": detail, "source_url": url, "notes": notes})

    total, small = total_row(entry), [p for p in entry["papers"] if p["small"]]
    add("Overview", "Account score", f"{account['account_score']} of 100, ranked {account['rank']} of {len(accounts)}",
        notes=f"{account['raw_points']} of {account['points_available']} points that could be measured. {account['notes']}")
    for key, value in account["points"].items():
        add("Overview", f"Points: {key.replace('_', ' ')}", value if value is not None else "",
            notes=f"Out of {config.ACCOUNT_WEIGHTS[key]}" + ("" if value is not None else "; not scored, no data"))
    add("Overview", "Background", target["notes"], target["ror_id"], "From targets.csv, not checked by the scanner")

    for row in entry["rows"]:
        add("Size and density", row["subfield"], f"{row['active_authors']} active authors, {row['works']} papers",
            notes="Past 12 months, papers with 15 or fewer authors"
                  + ("; people active in several subfields are counted once" if row["subfield"] == ALL_SUBFIELDS else ""))

    topics = Counter(p["topic_name"] for p in small)
    for topic, number in topics.most_common(8):
        names, totals = {}, Counter()
        for p in small:
            if p["topic_name"] == topic:
                names.update(p["authors"])
                totals.update(p["authors"].keys())
        leaders = ", ".join(f"{display_name(names[i])} ({n})" for i, n in totals.most_common(4))
        add("Most active groups", topic, f"{number} papers. Most active: {leaders}",
            notes="OpenAlex topics stand in for groups, because the data has no group membership. "
                  "Visitors who list the institute are included")

    grants = [r for r in feed if name in r["institution"] and r["type"] != "New paper"]
    for g in grants:
        add("Grants", g["date"], g["summary"], g["source_url"], g["notes"])
    if not grants:
        add("Grants", "None recorded", "", "", f"Coverage: {coverage}. This is a gap in the data, not a finding")

    warm = [r for r in routes if name in r["institutions"]]
    for r in warm:
        for paper in r["papers"]:
            add("Warm routes", r["name"], f"{paper['fp_person']}, via \"{paper['title']}\"", paper["url"])
    if not warm:
        add("Warm routes", "None found", "", "", "No co-author of a confirmed FirstPrinciples person is listed here")

    add("AI interest", "Share of abstracts mentioning AI or formal proof", f"{entry['ai']['ai_share']:.1%}",
        notes=f"{entry['ai']['ai_works']} of {entry['ai']['abstracts']} abstracts, found by keyword")
    using_ai = {}
    for p in people:
        for paper in p["papers"]:
            if paper["mentions_ai_or_formal"] and any(
                    w["author_id"] in p["author_ids"] and name in w["institutions"] for w in paper["people"]):
                using_ai.setdefault(paper["arxiv_id"], (paper, []))[1].append(p["name"])
    for paper, names in using_ai.values():
        add("AI interest", "; ".join(names), paper["hook"], paper["url"], "Hook needs review")

    papers = [r for r in feed if name in r["institution"] and r["type"] == "New paper"]
    for p in papers:
        add("Recent papers", p["date"], f"{p['person']}: {p['summary'].removeprefix('New arXiv paper: ')}", p["source_url"],
            "People are those at any target institution" if ";" in p["institution"] else "")
    if not papers:
        add("Recent papers", "None in the latest 7 days", "", "", "No matching arXiv papers in the window")

    for role, why in (("Institute director or executive lead", "Approves institute-wide tools"),
                      ("Faculty chair or head of research", "Can sponsor a pilot across groups"),
                      ("Research computing or IT lead", "Reviews security, data handling and access"),
                      ("Training or graduate program lead", "Reaches students and postdocs")):
        add("Decision makers to identify", role, why, target["ror_id"],
            "Suggested role, not confirmed. Names are blank because the scanner doesn't read staff pages")
    add("Competing programs", target["competing_program"] or "None recorded", "", "",
        "From targets.csv" if target["competing_program"] else "None is noted in targets.csv; nobody has searched for one")
    for question in ("Which groups already pay for AI tools, and from which budget?",
                     "Who decides on an institute-wide tool, and what review does it need?",
                     "How do groups check long calculations today?",
                     "Is there a policy on putting unpublished work into AI tools?",
                     "Which NSERC grants has the institute won in the past 18 months?"):
        add("Open questions", question, "", "", "To ask or research; the data can't answer it")
    return rows


def ai_workflow_rows(ranked: list, checked: list) -> list[dict]:
    """People whose papers were checked by hand: AI or a proof assistant did part of the work, or they respond to it."""
    rows = []
    for item in checked:
        for p in ranked:
            paper = next((x for x in p["papers"] if x["arxiv_id"] == item["arxiv_id"]), None)
            if paper:
                rows.append({
                    "group": item["group"], "name": p["name"], "institution": seat(p), "account": p["institution"],
                    "likely_role_estimate": p["role"], "subfield": paper["scored_category"],
                    "paper_title": paper["title"], "arxiv_link": paper["url"], "paper_date": paper["submitted"],
                    "evidence": item["evidence"], "hook": paper["hook"], "person_score": p["person_score"],
                    "overall_rank": p["overall_rank"], "needs_review": True, "source_url": paper["url"],
                    "notes": "Group chosen by reading the abstract and comments; the evidence is a direct quote. "
                             + person_notes(p)})
    return rows


def lab_order(found: dict) -> list[dict]:
    """Labs with the most AI-using papers first, then the most theory people. An order, not a score."""
    return sorted(found["labs"], key=lambda s: (-len(s["ai_papers"]), -s["theory_people"]))


def lab_rows(found: dict, accounts: list) -> list[dict]:
    ranks = {a["institution"]: a["rank"] for a in accounts}
    rows = []
    for s in lab_order(found):
        lab, count = s["lab"], Counter(a["theme"] for a in s["awards"])
        notes = ["People are anyone who lists the lab on a paper, so visitors and joint appointments are included"]
        if not lab["target_name"]:
            notes.append("Not one of the 25 targets, so it has no account rank")
        if not lab["doe_name"]:
            notes.append("Not an Energy Department lab, so award fields are blank")
        if not s["warm"]:
            notes.append("No warm route found")
        rows.append({
            "lab": lab["lab"], "country": lab["country"], "on_target_list": bool(lab["target_name"]),
            "account_rank": ranks.get(lab["target_name"]), "arxiv_papers": s["papers"],
            "theory_papers": s["theory_papers"], "theory_people": s["theory_people"],
            "theory_papers_in_main_scan_categories": s["read_by_main_scan"], "ai_papers": len(s["ai_papers"]),
            "main_theory_fields": ", ".join(f"{name} ({n})" for name, n in s["top_fields"]),
            "most_active_people": ", ".join(f"{display_name(name)} ({n})" for name, n in s["most_active"]),
            **{f"awards_{theme}": count[theme] if lab["doe_name"] else None for theme in labs.THEMES},
            "active_doe_awards": len(s["awards"]) if lab["doe_name"] else None,
            "warm_route": "; ".join(f"{display_name(name)}: {route_text(p)}" for name, p in s["warm"].items()),
            "source_url": AUTHOR_PAGE + lab["openalex_id"], "notes": "; ".join(notes)})
    return rows


def lab_lead_rows(found: dict) -> list[dict]:
    """Named people at labs: authors of checked AI papers, then leaders of relevant awards."""
    rows, meaning = [], {"ai": "Uses AI in the research", "disclosed": "Discloses AI use", "tests": "Tests AI models"}
    for ident, item in found["checked"].items():
        paper = found["papers"].get(ident)
        if item["group"] == "other" or not paper:
            continue
        people = {}
        for lab, authors in found["authors"].items():
            for a in authors.get(ident, []):
                people.setdefault(display_name(a["name"]), []).append(lab)
        hook = found["hooks"].get(ident, {})
        for name, places in people.items():
            rows.append({
                "kind": "Paper", "group": meaning[item["group"]], "name": name, "lab": "; ".join(places),
                "title": paper["title"], "date": paper["submitted"], "field": paper["primary_category"],
                "evidence": item["evidence"], "hook": hook.get("hook"), "theo_fit": hook.get("theo_fit"),
                "needs_review": True, "source_url": paper["url"],
                "notes": "The evidence is a direct quote from the arXiv listing"})
    rows.sort(key=lambda r: (r["date"], r["title"]), reverse=True)
    short = {s["lab"]["doe_name"]: s["lab"]["lab"] for s in found["labs"] if s["lab"]["doe_name"]}
    for theme, label in labs.THEMES.items():
        for a in sorted((a for a in found["awards"] if a["theme"] == theme),
                        key=lambda a: a["latest_award_date"], reverse=True):
            rows.append({
                "kind": "Award", "group": label, "name": display_name(a["person"]),
                "lab": next((v for k, v in short.items() if a["lab"].startswith(k)), a["lab"]),
                "title": a["title"], "date": a["latest_award_date"], "field": a["program_office"],
                "amount_usd": float(a["amount_to_date"]), "end_date": a["end_date"], "evidence": a["evidence"],
                "needs_review": True, "source_url": labs.AWARD_SEARCH,
                "notes": f"Award {a['award_number']}; search for that number at the source link. "
                         "The date is the latest funding action and the amount is the total so far"
                         + ("" if a["evidence"] or theme == "theory" else "; the source gives no abstract")})
    return rows


def clean(value):
    return CONTROL.sub("", value) if isinstance(value, str) else value


def write_tabs(tabs: dict, folder=config.OUTPUT_DIR) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    book = Workbook()
    book.remove(book.active)
    for name, (columns, rows) in tabs.items():
        with (folder / f"{name}.csv").open("w", newline="", encoding="utf-8-sig") as file:
            writer = csv.DictWriter(file, columns, restval="")
            writer.writeheader()
            writer.writerows(rows)

        sheet = book.create_sheet(name)
        sheet.append(columns)
        for number, row in enumerate(rows, start=2):
            for position, column in enumerate(columns, start=1):
                cell = sheet.cell(number, position, clean(row.get(column)))
                if isinstance(cell.value, str):
                    cell.data_type = "s"  # so a title that starts with "=" isn't run as a formula
                    if column in ("source_url", "arxiv_link") and cell.value.startswith("http"):
                        cell.hyperlink, cell.style = cell.value, "Hyperlink"
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        for position, column in enumerate(columns, start=1):
            head = sheet.cell(1, position)
            head.font, head.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F3A5F")
            head.alignment = Alignment(wrap_text=True, vertical="center")
            longest = max((len(str(r.get(column) or "")) for r in rows), default=0)
            sheet.column_dimensions[get_column_letter(position)].width = min(max(longest, 10) + 2, 50)
        sheet.freeze_panes = "C2"
        sheet.auto_filter.ref = sheet.dimensions
    temp = folder / "scanner_v0.tmp.xlsx"
    book.save(temp)
    temp.replace(folder / "scanner_v0.xlsx")


def build(targets, accounts, entries, funding, recent, ranked, routes, lab_data=None) -> dict:
    places = {t["institution"]: f"{t['country']} {t['type'].replace('_', ' ')}" for t in targets}
    feed = feed_rows(funding["triggers"] + (lab_data["triggers"] if lab_data else []), recent)
    tabs = {"market_map": market_rows(accounts, entries)}
    target = next((t for t in targets if t["institution"] == PERIMETER), None)
    if target:
        tabs["account_brief_perimeter"] = brief_rows(
            target, next(a for a in accounts if a["institution"] == PERIMETER), accounts,
            next(e for e in entries if e["institution"] == PERIMETER and e["scored"]), ranked, feed, routes,
            funding["coverage"][PERIMETER])
    tabs["trigger_feed"] = feed
    cards = choose_cards(ranked)
    tabs["people_cards"] = card_rows(cards)
    tabs["discovery_list"] = discovery_rows(choose_discovery(ranked, cards, places), places)
    tabs["ai_workflow"] = ai_workflow_rows(ranked, [p for p in read_ai_papers() if p["group"] != "other"])
    if lab_data:
        tabs["national_labs"] = lab_rows(lab_data, accounts)
        tabs["lab_leads"] = lab_lead_rows(lab_data)
    return {name: (list(dict.fromkeys(c for r in rows for c in r)) or ["notes"], rows) for name, rows in tabs.items()}
