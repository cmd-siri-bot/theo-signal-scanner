"""Run every finished step in order. Saved responses are reused from cache/."""

import sys

from scanner import config, fp_people, institutions
from scanner.http_cache import BudgetExceeded, Client, FetchError


def main() -> int:
    client = Client(config.load_settings())
    try:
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
    except (BudgetExceeded, FetchError) as error:
        print(f"Stopped: {error}", file=sys.stderr)
        return 1
    finally:
        print(client.log.summary())
    return 0


if __name__ == "__main__":
    sys.exit(main())
