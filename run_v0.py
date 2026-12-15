"""Run every finished step in order. Saved responses are reused from cache/."""

import argparse
import sys
from datetime import date

from scanner import config, fp_people, institutions, market_map
from scanner.http_cache import BudgetExceeded, Client, FetchError


def run(client, targets_wanted: list | None, windows) -> None:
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


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    size = parser.add_mutually_exclusive_group()
    size.add_argument("--pilot", action="store_true", help="only the 3 pilot institutions")
    size.add_argument("--all", action="store_true", help="all 25 institutions (the default)")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today(),
                        help="count back from this date, YYYY-MM-DD (default: today)")
    args = parser.parse_args()

    client = Client(config.load_settings())
    try:
        run(client, config.PILOT_INSTITUTIONS if args.pilot else None, config.Windows(args.as_of))
    except (BudgetExceeded, FetchError) as error:
        print(f"Stopped: {error}", file=sys.stderr)
        return 1
    finally:
        print(client.log.summary())
    return 0


if __name__ == "__main__":
    sys.exit(main())
