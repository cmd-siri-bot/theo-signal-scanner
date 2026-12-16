"""Run every finished step in order. Saved responses are reused from cache/."""

import argparse
import sys
from datetime import date

from scanner import config, fp_people, grants, hooks, institutions, labs, market_map, outputs, papers, scoring
from scanner.http_cache import BudgetExceeded, Client, FetchError


def run(client, targets_wanted: list | None, windows, hook_limit: int | None) -> None:
    targets = institutions.run(client)
    unsure = [t["institution"] for t in targets if t["match_confidence"] not in ("high", "confirmed")]
    print(f"Institutions: {len(targets) - len(unsure)} of {len(targets)} matched with high confidence")
    for name in unsure:
        print(f"  check: {name}")

    found = fp_people.run(client, targets)
    for person in found["people"]:
        print(f"FirstPrinciples: {person['name']}: {person['confidence']}")
    for name in found["unlisted"]:
        print(f"  not on our list, but names FirstPrinciples on a paper: {name}")
    coauthors, found_routes = found["coauthors"], found["routes"]
    print(f"Warm routes: {len(found['coauthors'])} co-authors, {len(found['routes'])} at target institutions")

    chosen = [t for t in targets if targets_wanted is None or t["institution"] in targets_wanted]
    print(f"Market map, {windows.market_start} to {windows.as_of}:")
    entries = market_map.run(client, chosen, windows)
    for entry in entries:
        total = next(r for r in entry["rows"] if r["subfield"] == market_map.ALL_SUBFIELDS)
        print(f"  {entry['counted_at']} ({entry['scope']}{', scored' if entry['scored'] else ''}): "
              f"{total['active_authors']} authors, {total['works']} papers, AI share {entry['ai']['ai_share']}")

    recent = papers.run(client, targets, windows)
    print("arXiv papers found in OpenAlex, by submission day:")
    for day, (matched, total) in recent["rates"].items():
        inside = "  in window" if recent["start"] <= day <= recent["end"] else ""
        print(f"  {day}: {matched} of {total}{inside}")
    print(f"Recent papers, {recent['start']} to {recent['end']}:")
    for label, number in recent["counts"].items():
        print(f"  {label}: {number}")

    funding = grants.run(client, chosen, windows, {t["institution"] for t in targets})
    print(f"Grants, {windows.grants_start} to {windows.as_of}:")
    for name, covered in funding["coverage"].items():
        found = [t for t in funding["triggers"] if t["institution"] == name]
        own = sum(t["scope"] == "own" for t in found)
        print(f"  {name}: {own} own, {len(found) - own} parent ({covered})")

    names = {t["institution"] for t in chosen}
    if hook_limit is None:
        pool, first_day = recent["papers"], recent["start"]
    else:
        print(f"Looking for {hook_limit} papers across all targets:")
        pool, first_day = papers.add_older(client, targets, recent, hook_limit)
        pool = hooks.sample(pool, hook_limit)
    pool = papers.only_at(pool, names)
    rows = hooks.run(client.settings, client.log, pool, None)
    written = sum(bool(r["hook"]) for r in rows)
    print(f"Hooks: {written} written and {len(rows) - written} left blank, "
          f"from papers submitted {first_day} to {recent['end']}. All need review.")
    if rows and targets_wanted is None:  # a pilot must not replace the full review file
        hooks.write_review(config.OUTPUT_DIR / "hooks_for_review.csv", rows, pool)

    accounts = scoring.score_accounts(chosen, entries, funding, found_routes)
    print("Account scores:")
    for a in accounts:
        print(f"  {a['rank']}. {a['institution']}: {a['account_score']} "
              f"({a['raw_points']} of {a['points_available']} points)")
    on_topic = [p for p in pool if scoring.on_topic(p)]
    print(f"People: chosen from {len(on_topic)} papers; {len(pool) - len(on_topic)} applied papers left out")
    people = scoring.gather_people(on_topic, rows)
    scoring.add_history(client, people, windows)
    ranked = scoring.score_people(people, accounts, coauthors, funding["triggers"], scoring.read_ai_papers())
    lab_data = None
    if targets_wanted is None:
        lab_data = labs.run(client, windows, coauthors)
        print("National labs, all theory and math categories:")
        for s in outputs.lab_order(lab_data):
            print(f"  {s['lab']['lab']}: {s['theory_people']} theory people, {s['theory_papers']} theory papers, "
                  f"{len(s['ai_papers'])} using AI")
        for paper in lab_data["unread"]:
            print(f"  mentions AI but not read yet: {paper['url']} {paper['title']}")
    tabs = outputs.build(chosen, accounts, entries, funding, papers.only_at(recent["papers"], names), ranked,
                         found_routes, lab_data)
    outputs.write_tabs(tabs)
    print(f"Saved {config.OUTPUT_DIR / 'scanner_v0.xlsx'}: "
          + ", ".join(f"{name} {len(rows)}" for name, (_, rows) in tabs.items()))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    size = parser.add_mutually_exclusive_group()
    size.add_argument("--pilot", action="store_true", help="only the 3 pilot institutions")
    size.add_argument("--all", action="store_true", help="all 25 institutions (the default)")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today(),
                        help="count back from this date, YYYY-MM-DD (default: today)")
    parser.add_argument("--hooks", type=int, default=None, metavar="N",
                        help="use N papers for hooks and people, going back past 7 days if needed "
                             "(default: the latest 7 days). New papers cost about $0.007 each")
    args = parser.parse_args()
    if args.hooks is not None and args.hooks < 0:
        parser.error("--hooks can't be negative")

    client = Client(config.load_settings())
    try:
        run(client, config.PILOT_INSTITUTIONS if args.pilot else None, config.Windows(args.as_of),
            args.hooks)
    except (BudgetExceeded, FetchError, ValueError) as error:
        print(f"Stopped: {error}", file=sys.stderr)
        return 1
    finally:
        print(client.log.summary())
    return 0


if __name__ == "__main__":
    sys.exit(main())
