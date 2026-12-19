# Progress

Update this at the end of every session and commit it, so either machine can pick up where the other left off.

## Status
In progress. Plan approved, all 10 steps built and tested on the Mac. The hooks, workbook and insights are waiting for Siri's review.

## Done
- Spec written (`BRIEF.md`) and project rules set (`CLAUDE.md`)
- Target list (`data/targets.csv`) and FirstPrinciples researcher list (`data/fp_researchers.csv`)
- `PLAN.md` approved, using the recommended option for every decision in section 1
- Step 1: config, cache and cost log (`scanner/config.py`, `scanner/http_cache.py`). 21 offline tests pass, and a live check against ROR, NSF, arXiv and OpenAlex worked.

- Step 2: all 25 institutions matched (`scanner/institutions.py`, results in `data/targets.csv`). 23 are high confidence. IPAM and ICERM have no ROR record, so they are found by affiliation text. Siri confirmed all 25 on 2026-12-15.
- Step 3: FirstPrinciples people and co-authors (`scanner/fp_people.py`, results in `data/fp_researchers.csv`). Siri reviewed the list on 2026-12-15: 7 people are used, giving 6 warm routes.
- Step 4: market map for the 3 pilot institutions (`scanner/market_map.py`). Results are in `PLAN.md`; the spreadsheet tab comes in step 8. 50 offline tests pass.
- Step 5: recent arXiv papers (`scanner/papers.py`). 17 papers for the pilot and 90 for all 25 targets, submitted 2026-12-04 to 2026-12-10. 72 offline tests pass.
- Step 6: NSF grants for all US targets (`scanner/grants.py`). Five awards were compared with nsf.gov and matched. `data/nserc_manual.csv` has its headers.

## In progress
- Step 7: Claude hooks (`scanner/hooks.py`). All 1,000 written by 2026-12-16, in `output/hooks_for_review.csv` on the Mac. 85 offline tests pass. Siri has not reviewed the hooks yet. Findings are in `PLAN.md`.

- Step 8: scores and the five-tab workbook for the 3 pilot institutions (`scanner/scoring.py`, `scanner/outputs.py`). 
- Step 9: the workbook for all 25 institutions, with at most 4 people cards per account. 102 offline tests pass. Siri has not reviewed it yet. Findings are in `PLAN.md`.
- Step 10: `output/REPORT.html`, `output/WALKTHROUGH.md` and an `ai_workflow` tab. A fresh clone ran the pilot from an empty cache, and reproduced the full results from the saved cache. 106 offline tests pass.
- National labs (`scanner/labs.py`): `national_labs` and `lab_leads` tabs, 9 lab awards in the trigger feed, and Part 3 of the report. 112 offline tests pass. Siri has not reviewed it yet. Findings are at the end of `PLAN.md`.
- Industry labs (`scanner/industry_boards.py`, `industry_jobs.py`, `industry_awards.py`, `industry_grants_ca.py`, `industry_merge.py`): 70 commercial labs from `data/industry_targets_v0.csv`. Job boards found for 18 of 70 (raw careers pages mostly don't show an ATS link). US awards counted for 48 of 70 and Canadian grants for 16. `industry_prospects` and `industry_top25` tabs added to the workbook; CSVs in `output/industry/`. Job data for 16 of 70 labs: Greenhouse, Lever, Ashby, plus Workday (Booz Allen, Boeing, Intel, KLA) and SmartRecruiters (Western Digital) read by keyword search. Job boards found: 19 of 70 (QuEra added by hand after Firecrawl rendering; the other 7 Firecrawl tries found nothing, 8 credits used). `scanner/industry_people.py` adds an `industry_people` tab: 138 people at 23 of the top 25 labs from OpenAlex affiliations on physics and maths papers in the last 12 months. Draft only: the award name matches in `matches.csv` and the `check` boards haven't been reviewed.

## Next
0. Industry labs: review `output/industry/matches.csv` (copy decisions into `data/award_matches_reviewed.csv` with columns name, recipient, decision ok/no); find job boards for the other 52 labs (render the careers pages with Firecrawl, about 52 credits, or fill `data/boards_manual.csv`); try Workday on one lab; refine the theory-role keywords
1. Siri reads a sample of the hooks in `output/hooks_for_review.csv`
2. Siri fills in `data/nserc_manual.csv` for the top 5 Canadian accounts
3. Siri reviews `output/REPORT.html` and the workbook before the interview
4. Siri decides whether to add Lawrence Berkeley and Argonne to the target list
5. Read hep-ph, hep-lat and nucl-th for universities too, so they compare fairly with labs. The cost hasn't been estimated, so agree it with Siri first
6. Run it on Cortana when Siri is back with it. It has never been run on Windows, and that isn't blocking anything

To set up a machine: `python -m venv .venv`, install `requirements.txt` with that environment's Python, and fill in `.env`.
To run the scanner so far: `python run_v0.py --pilot`. It sends new papers to Claude at about $0.007 each: the latest 7 days by default, or N papers with `--hooks N`. To reuse the saved results, run `python run_v0.py --as-of 2026-12-15 --hooks 1000`, with `--pilot` for only 3 institutions.
To run the tests: `python -m unittest discover -s tests -t .`

## Blockers and open questions
- iCloud syncs `Documents` on the Mac and moved about 15,000 project files off the disk, which made runs hang. Siri is keeping the repo there, so the folder needs **Keep Downloaded** set in Finder. The files were downloaded again on 2026-12-16.
- Optional: confirm the OpenAlex profiles of Mikelsons, Abram, Kani and Farquhar. To accept one, move its ID from `to_confirm` to `openalex_author_id` in `data/fp_researchers.csv` and set `confidence` to `confirmed`.
- The code has not been run on Windows yet.

## Session log
| Date | Machine | What happened |
| --- | --- | --- |
| 2026-12-15 | Mac | Wrote and approved the plan; built and tested step 1 |
| 2026-12-15 | Mac | Built and tested step 2; Siri confirmed Randy Davila is FirstPrinciples staff |
| 2026-12-15 | Mac | Siri confirmed the institution matches; built and tested step 3 |
| 2026-12-15 | Mac | Built and tested step 4 on the pilot |
| 2026-12-15 | Mac | Siri reviewed the FirstPrinciples list; built and tested step 6 |
| 2026-12-15 | Mac | Finished step 5 after arXiv's limit cleared |
| 2026-12-15 | Mac | Built step 7 and sent the first 10 papers to Claude |
| 2026-12-16 | Mac | Wrote 1,000 hooks; found that iCloud was moving project files off the disk; widened the AI keywords |
| 2026-12-16 | Mac | Built step 8: scores and the pilot workbook |
| 2026-12-16 | Mac | Finished step 9: workbook for all 25 institutions |
| 2026-12-16 | Mac | Finished step 10: insights, walkthrough and clean-clone runs |
| 2026-12-16 | Mac | Three scoring fixes to match Theo, workbook rebuilt, one report document |
| 2026-12-16 | Mac | Added national lab data: a year of theory papers, Energy Department awards and two new tabs |
| 2026-12-19 | Mac | Industry labs: job boards, US awards, Canadian grants, prospects and top 25 draft |
