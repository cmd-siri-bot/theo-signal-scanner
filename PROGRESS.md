# Progress

Update this at the end of every session and commit it, so either machine can pick up where the other left off.

## Status
In progress. Plan approved, steps 1 to 4 of 10 built and tested. Step 3 is still waiting for Siri to confirm author IDs.

## Done
- Spec written (`BRIEF.md`) and project rules set (`CLAUDE.md`)
- Target list (`data/targets.csv`) and FirstPrinciples researcher list (`data/fp_researchers.csv`)
- `PLAN.md` approved, using the recommended option for every decision in section 1
- Step 1: config, cache and cost log (`scanner/config.py`, `scanner/http_cache.py`). 21 offline tests pass, and a live check against ROR, NSF, arXiv and OpenAlex worked.

- Step 2: all 25 institutions matched (`scanner/institutions.py`, results in `data/targets.csv`). 23 are high confidence. IPAM and ICERM have no ROR record, so they are found by affiliation text. Siri confirmed all 25 on 2026-12-15.
- Step 3: FirstPrinciples people and co-authors (`scanner/fp_people.py`, results in `data/fp_researchers.csv`). 5 of 10 are high confidence, giving 4 warm routes.
- Step 4: market map for the 3 pilot institutions (`scanner/market_map.py`). Results are in `PLAN.md`; the spreadsheet tab comes in step 8. 50 offline tests pass.

## Next
1. Siri confirms the author IDs in the `to_confirm` column of `data/fp_researchers.csv`. To accept one, move it to `openalex_author_id` and set `confidence` to `confirmed`.
2. Step 5: recent arXiv papers for the pilot (`scanner/papers.py`)

To set up a machine: `python -m venv .venv`, install `requirements.txt` with that environment's Python, and fill in `.env`.
To run the scanner so far: `python run_v0.py --pilot`
To run the tests: `python -m unittest discover -s tests -t .`

## Blockers and open questions
- Which OpenAlex profiles belong to Mikelsons, Abram, Kani, Farquhar and Stewart?
- Should Khashayar Khajavi, Rise Adhikari and Erin Mentuch Cooper join the FirstPrinciples list? Their papers list FirstPrinciples as an affiliation.
- The code has not been run on Windows yet.

## Session log
| Date | Machine | What happened |
| --- | --- | --- |
| 2026-12-15 | Mac | Wrote and approved the plan; built and tested step 1 |
| 2026-12-15 | Mac | Built and tested step 2; Siri confirmed Randy Davila is FirstPrinciples staff |
| 2026-12-15 | Mac | Siri confirmed the institution matches; built and tested step 3 |
| 2026-12-15 | Mac | Built and tested step 4 on the pilot |
