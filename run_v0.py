"""Run every finished step in order. Saved responses are reused from cache/."""

import argparse
import sys
from datetime import date

from scanner import config, fp_people, grants, hooks, institutions, market_map, papers
from scanner.http_cache import BudgetExceeded, Client, FetchError


def run(client, targets_wanted: list | None, windows, hook_limit: int) -> None:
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
    print(f"Warm routes: {len(found['coauthors'])} co-authors, {len(found['routes'])} at target institutions")

    chosen = [t for t in targets if targets_wanted is None or t["institution"] in targets_wanted]
    print(f"Market map, {windows.market_start} to {windows.as_of}:")
    for entry in market_map.run(client, chosen, windows):
        total = next(r for r in entry["rows"] if r["subfield"] == market_map.ALL_SUBFIELDS)
        print(f"  {entry['counted_at']} ({entry['scope']}{', scored' if entry['scored'] else ''}): "
              f"{total['active_authors']} authors, {total['works']} papers, AI share {entry['ai']['ai_share']}")

    recent = papers.run(client, chosen, windows)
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

    if not hook_limit:
        print("Hooks: none requested. Add --hooks N to write them.")
        return
    print(f"Looking for {hook_limit} papers to write hooks for:")
    pool, first_day = papers.add_older(client, chosen, recent, hook_limit)
    rows = hooks.run(client.settings, client.log, pool, hook_limit)
    written = [r for r in rows if r["hook"]]
    print(f"Hooks: {len(written)} written and {len(rows) - len(written)} left blank, "
          f"from papers submitted {first_day} to {recent['end']}. All need review.")
    if rows:
        print(f"  ${sum(r['usd'] for r in rows) / len(rows):.4f} per paper")
        hooks.write_review(config.OUTPUT_DIR / "hooks_for_review.csv", rows, pool)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    size = parser.add_mutually_exclusive_group()
    size.add_argument("--pilot", action="store_true", help="only the 3 pilot institutions")
    size.add_argument("--all", action="store_true", help="all 25 institutions (the default)")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today(),
                        help="count back from this date, YYYY-MM-DD (default: today)")
    parser.add_argument("--hooks", type=int, default=0, metavar="N",
                        help="write hooks for N papers, going back past 7 days if needed; "
                             "this calls Claude, which costs money (default: 0)")
    args = parser.parse_args()
    if args.hooks < 0:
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
