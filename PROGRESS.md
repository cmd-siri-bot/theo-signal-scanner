# Progress

Update this at the end of every session and commit it, so either machine can pick up where the other left off.

## Status
In progress. Plan approved, steps 1 and 2 of 10 built and tested. Step 2 is waiting for Siri's review.

## Done
- Spec written (`BRIEF.md`) and project rules set (`CLAUDE.md`)
- Target list (`data/targets.csv`) and FirstPrinciples researcher list (`data/fp_researchers.csv`)
- `PLAN.md` approved, using the recommended option for every decision in section 1
- Step 1: config, cache and cost log (`scanner/config.py`, `scanner/http_cache.py`). 21 offline tests pass, and a live check against ROR, NSF, arXiv and OpenAlex worked.

- Step 2: all 25 institutions matched (`scanner/institutions.py`, results in `data/targets.csv`). 23 are high confidence. IPAM and ICERM have no ROR record, so they are medium and found by affiliation text. 31 offline tests pass.

## Next
1. Siri reviews the institution matches. Set `match_confidence` to `confirmed` on a row to lock it.
2. Step 3: FirstPrinciples authors and co-authors, then Siri confirms the IDs

To set up a machine: `python -m venv .venv`, install `requirements.txt` with that environment's Python, and fill in `.env`.
To run the scanner so far: `python run_v0.py`
To run the tests: `python -m unittest discover -s tests -t .`

## Blockers and open questions
- Score CRM and PIMS as their universities? See "Found in step 2" in `PLAN.md`.
- The code has not been run on Windows yet.

## Session log
| Date | Machine | What happened |
| --- | --- | --- |
| 2026-12-15 | Mac | Wrote and approved the plan; built and tested step 1 |
| 2026-12-15 | Mac | Built and tested step 2; Siri confirmed Randy Davila is FirstPrinciples staff |
