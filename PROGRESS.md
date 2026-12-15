# Progress

Update this at the end of every session and commit it, so either machine can pick up where the other left off.

## Status
In progress. Plan approved, step 1 of 10 built and tested.

## Done
- Spec written (`BRIEF.md`) and project rules set (`CLAUDE.md`)
- Target list (`data/targets.csv`) and FirstPrinciples researcher list (`data/fp_researchers.csv`)
- `PLAN.md` approved, using the recommended option for every decision in section 1
- Step 1: config, cache and cost log (`scanner/config.py`, `scanner/http_cache.py`). 21 offline tests pass, and a live check against ROR, NSF, arXiv and OpenAlex worked.

## Next
1. Step 2: match all 25 institutions to ROR and OpenAlex (`scanner/institutions.py`), then Siri reviews the table
2. Step 3: FirstPrinciples authors and co-authors, then Siri confirms the IDs

To set up a machine: `python -m venv .venv`, install `requirements.txt` with that environment's Python, and fill in `.env`.
To run the tests: `python -m unittest discover -s tests -t .`

## Blockers and open questions
- Is Randy Davila FirstPrinciples staff? Until Siri confirms, he earns no warm-route points.
- The code has not been run on Windows yet.

## Session log
| Date | Machine | What happened |
| --- | --- | --- |
| 2026-12-15 | Mac | Wrote and approved the plan; built and tested step 1 |
