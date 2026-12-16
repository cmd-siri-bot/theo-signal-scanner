# Plan: research signal scanner v0

Status: **approved by Siri on 2026-12-15, with the recommended option for every decision in section 1.**

Before planning, I made a few small read-only calls to ROR, OpenAlex, NSF and arXiv to test the brief's assumptions. Anything marked "checked" below comes from those calls.

## 1. Decisions for Siri

If you approve without comment, I'll build the recommended option.

| # | Question | Recommendation |
| --- | --- | --- |
| 1 | **Which papers count as "past 7 days"?** OpenAlex had 0 of 100 sampled arXiv papers that were one day old, and 97 of 100 that were seven days old. Without OpenAlex we can't see institutions. | Use a 7-day window that ends a few days ago. I'll measure the lag in the pilot, set the end date from it, and print the exact dates in the output. |
| 2 | **What triggers the "why now" override?** The brief counts new papers as triggers, and every person card has a new paper. Everyone would jump to the top. | Only grants and program starts in the past 60 days count. Papers stay in the feed but don't override the score. |
| 3 | **How do we score an institute inside a university?** Using the parent's ROR gives Fields all of Toronto: 838 works instead of 13. KITP would go from 70 to at least UCSB's 540. | Score on the institute's own works. Show the parent's numbers in separate columns, never added in. |
| 4 | **How do we score accounts NSF can't cover?** Canadian accounts have no NSF data here. DOE labs and Flatiron are mainly funded elsewhere. All would lose up to 20 points for missing data. | Leave the grant score blank, rescale the score to the points available, and show both raw and rescaled scores. Fill in NSERC by hand for the top 5 Canadian accounts. |
| 5 | **What does "research density" mean?** Raw volume favours big universities: MIT has 2,083 works and Perimeter 572. | Score on distinct active authors, on a log scale. Also show works and works per author. |
| 6 | **Who gets the 10 "room to expand" points?** `targets.csv` has no field for this, and the notes don't settle it. | 10 points if `type` is `institute` or the notes mention a department, division, theory group or thematic program. You can override it per account. |
| 7 | **Is Randy Davila staff?** | **Answered 2026-12-15:** yes, Member of Technical Staff. His co-authors can count as warm routes once his OpenAlex IDs are confirmed in step 3. |
| 8 | **Should we send your email to arXiv and NSF?** `.env.example` has a `CONTACT_EMAIL` for the User-Agent. | Send no email unless you fill it in. |

**Needed from you before the pilot:** a `.env` with your OpenAlex key, Anthropic key and `CLAUDE_MODEL`. There is no `.env` on this Mac yet.

## 2. What looks wrong or unclear in the brief

### Conflicts between rules

- **NSF responses contain emails and phone numbers.** Every award includes `piEmail`, `poEmail`, `poPhone` and `awardeePhone`, and the `pi` field has the email inside it. Caching "every response" would break the "store no email addresses" rule. I'll strip these before anything reaches disk. arXiv comments and affiliation strings get the same email filter.
- **`WALKTHROUGH.md` won't sync.** It belongs in `output/`, which git ignores. The same goes for the workbook. I'll follow the rule, so copy them yourself if you need them on Cortana.
- **Market map counts could include huge collaborations.** The 15-author limit applies only to Step 2, but one large experiment can add many "active researchers" to a lab. I'll apply the limit to the scored counts too and show the unfiltered count beside them.

### Matching institutions (checked)

The ROR matcher's `chosen` flag isn't enough to set confidence. It picked nothing for 8 of the 25 targets, including Perimeter, Princeton, Berkeley and the Institute for Advanced Study.

| Target | Problem | Fix |
| --- | --- | --- |
| Institute for Advanced Study | Three institutes share the name; two are German | Use the US record, `00f809463` |
| SLMath | Listed under its old name, Mathematical Sciences Research Institute | Use `05hs5r386` |
| CRM, PIMS | The matcher returned the university instead | Use their own records, `03czdsq06` and `04w49dw51`, with the university as parent |
| IPAM, ICERM | No ROR record found | Search affiliation text for the institute's name; leave the ROR blank with a note |
| UCLA, UCSB, Berkeley | The University of California System scores higher | Match the campus, never the system |

I'll also fill in the missing parents for CRM and PIMS. PIMS spans several universities, so UBC is only its listed host here.

### Data gaps

- **About 27% of recent arXiv papers in our subfields have no institution in OpenAlex** (checked: 1,351 of 1,848 have one). We'll miss some researchers, and I'll report how many papers were dropped.
- **Subfields:** all seven IDs match their names (section 6). Quantum information does sit under Atomic and Molecular Physics, and Optics: 329 of the arXiv papers mentioning "quantum error correction" are there, against 14 in the next subfield. That subfield also holds laser and atomic physics, so I'll add a separate quantum information count.
- **Two relevant areas fall outside the seven subfields.** General relativity is filed under Astronomy, and quantum many-body theory under Condensed Matter. This will undercount Perimeter. I'll note it and leave a fix for v1.
- **FirstPrinciples authors are ambiguous.** OpenAlex returns 80 matches for Christopher Stewart and 18 for Xingyang Yu. It also splits Randy Davila across at least two profiles. Nobody gets high confidence on name alone.
- **"Lean" is an ordinary word.** I'll match phrases such as "Lean 4", "Lean theorem prover" and "mathlib", not "lean" alone.
- **Career stage is a guess.** Merged or split profiles distort first-publication dates, so the column will be called `likely_role_estimate`.
- **"3 countries or institution types"** can only mean types, because all targets are in Canada or the US.

### NSF API (partly checked)

- NSF's documentation page refused my direct request. I read its parameter list only as a search excerpt. Please open https://resources.research.gov/common/webapi/awardapisearch-v1.htm in a browser if you want to check it yourself.
- `awardeeName`, `startDateStart`, `startDateEnd` and `rpp` worked in test calls. I'll test `offset` and program filters before relying on them.
- The docs say `printFields` no longer works, and responses do return every field. The brief's plan to choose fields won't work, so I'll drop them after download.
- Results cover all sciences: Princeton's 93 awards include marine geology. I'll filter by NSF division and program, and log what gets excluded.
- Start dates can be in the future. The 60-day trigger will use the award date, and the feed will show both dates.
- IPAM and ICERM awards should appear under UCLA and Brown, so I'll search for those two by name.

### Found in step 2: program institutes have almost no papers of their own

Papers in our seven subfields over the past 12 months:

| Institute | Own papers | Host university |
| --- | --- | --- |
| IPAM | 0 | 756 |
| PIMS | 1 | 535 |
| SLMath | 4 | none |
| ICERM | 6 | 430 |
| Fields Institute | 13 | 838 |
| CRM | 31 | 297 |

Visitors to these institutes mostly publish under their home university. Decision 3 (score on own papers) will therefore rank them low whatever their real value.

**Decided 2026-12-15:** CRM and PIMS are scored as Université de Montréal and UBC (`score_on = parent` in `targets.csv`), with the institute's numbers in separate columns. Every other institute is still scored on its own papers.

### Found in step 3: warm routes are scarce

- The five high-confidence FirstPrinciples people have 136 co-authors. Four of them are now at a target institution: Max Hübner (Harvard), David C. Del Rey Fernández and Stephen L. Smith (Waterloo), and Charbel Farhat (Stanford).
- **Updated 2026-12-15:** Siri added Khashayar Khajavi and Rise Adhikari, which brings two more routes: Mandana Samiei and Wesley Chung (both McGill). That makes six routes from 142 co-authors.
- Siri added Erin Mentuch Cooper as a program contact only. Abram, Kani, Farquhar and Mikelsons stay unconfirmed, and Christopher Stewart is left out.
- Warm routes carry 15 points in both scores, so most accounts and people will get none. That is a real result, not missing data.
- Confirming Marcin Abram, Nickvash Kani and Collin Farquhar would add more, including co-authors at the Institute for Advanced Study, Los Alamos and MIT.
- OpenAlex counts MIT Lincoln Laboratory as part of MIT. Step 4 leaves it out.

### Found in step 4: market map for the pilot

Papers with 15 or fewer authors, 2025-12-15 to 2026-12-15:

| Counted at | Active authors | Papers | Quantum information authors | Papers mentioning AI |
| --- | --- | --- | --- | --- |
| Perimeter | 284 | 460 | 92 | 1.8% |
| KITP | 30 | 62 | 8 | 3.2% |
| UCSB (KITP's parent, not scored) | 373 | 363 | 66 | 6.8% |
| MIT | 1,505 | 1,518 | 277 | 11.2% |
| IAIFI (shown under MIT, not scored) | 68 | 87 | 10 | 44% |

- **Only research papers count.** OpenAlex also lists 88 recorded Perimeter talks, which credit speakers to Perimeter.
- **IAIFI is filed under both MIT and Harvard.** It is shown under MIT and will be left out of Harvard.
- **The seven subfields are broader than theory.** Atomic and Molecular Physics, and Optics is MIT's largest, with 594 authors, and includes experimental optics and medical imaging. University counts are therefore an upper limit on the theory market.
- **Author counts are approximate.** OpenAlex splits some people into several profiles: about 6% of names at Perimeter and 4% at MIT have more than one. Some of those are different people who share a name.
- **All-sizes counts are too low for big experiments,** because OpenAlex lists only the first 100 authors.
- **Checks:** fetched records matched OpenAlex's totals. The printed affiliation matched for every scored author at Perimeter and KITP, and for over 99% at MIT.

### Found in step 5: recent arXiv papers

Measured on 2026-12-15 over 14 days of submissions (2,633 papers).

- **OpenAlex runs about 5 days behind.** It had 99% of papers submitted 5 days earlier, 77% at 4 days, and none at 3 days or less. The code measures this on each run and ends the 7-day window on the latest day that is at least 90% covered.
- **The window was 2026-12-04 to 2026-12-10.** Of 1,425 papers, 17 have an author at a pilot institution (20 people) and 90 have an author at any of the 25 targets (153 people).
- **238 papers (17%) were dropped because OpenAlex lists no institution for them.** I couldn't estimate how many have target authors.
- **arXiv limited our requests** (HTTP 429) even though calls were 3 seconds apart. The code now waits 1, 2 and then 4 minutes when that happens.
- **Checks:** every matched paper's title and author count agree with arXiv, and all 20 pilot people list the target institution on their paper.

### Found in step 6: NSF grants, all targets

Awards dated 2025-06-15 to 2026-12-15. Five were compared with NSF's public pages, and investigator, dates, amount and title all matched.

- **NSF's paging loses awards.** Reading Brown, Stony Brook and Princeton page by page missed five. The code now asks for up to 100 at once, splits longer lists by date, and stops if the total disagrees with NSF's count.
- **NSF renamed its math division** from DMS to MMS during our window. The code accepts both.
- **Institute-level awards:** IAIFI ($24.9M, May 2026), SLMath ($17M), IPAM ($17M), ICERM ($16.5M) and the Institute for Advanced Study's School of Mathematics ($9M).
- **Eight awards from AIMing,** NSF's program for AI, formal methods and mathematical reasoning: two each at Stanford and UCLA, and one each at Caltech, Berkeley, Princeton and Brown. They are flagged `ai_for_math`.
- **Only three awards fall in the 60-day "why now" window,** because NSF makes most awards in summer. One of them is a $20K conference grant.
- **No NSF data** for the Canadian targets, the DOE labs or Flatiron. Their grant score stays blank.
- **Left out:** experimental physics, condensed matter theory and NSF's quantum technology programs, because they fall outside the brief's math and theoretical physics scope.

**Open question for step 8:** the plan scores grants by number of awards, so a $20K conference grant counts as much as IAIFI's $24.9M. Recommended: leave conference grants out of the score but keep them in the trigger feed.

### Found in step 7: the first 10 hooks

Sent on 2026-12-15 with `claude-sonnet-5-5` at high effort, taking papers from each arXiv category in turn. Claude Code checked each hook against its abstract. No specialist has read them.

- **Cost:** $0.0592 for 10, or about $0.006 each. That projects to about $0.10 for the 17 pilot papers and $0.53 for all 90.
- **Qualifiers dropped in two hooks:** 2612.07949 leaves out "on the same damping ladder", and 2612.10036 leaves out "under regularity assumptions".
- **Too technical:** most hooks stay close to the abstract's wording, so they are less plain than the brief asks for.
- **Narrow ratings:** heavy calculation came out as 1 for six papers and 2 for four, with no 0 or 3.
- **Theo fit leans one way:** 7 verification, 3 literature mapping, 0 group memory. An abstract rarely says how a group works, so group memory may never be chosen.
- **AI mentions:** 2 of 10, both correct. 2612.12420 explains an AI-driven result, and 2612.14103 uses Lean 4.
- **Formatting:** one answer had a stray brace. New answers with unbalanced braces are now retried.

### Found in step 7: 1,000 hooks

Siri asked for 1,000 papers on 2026-12-15. The 7-day window held only 90, so hooks go back to 2026-09-25. The trigger feed still uses 7 days. The prompt was changed twice first, to keep conditions, use plainer words and name any AI or Lean use.

- **Result:** 995 written, 5 blank, covering 1,367 people at target institutions. The run cost $6.58 ($0.0066 a paper).
- **Accuracy:** Claude Code read 20 random hooks against their abstracts. None invented a result, and 2 were loosely worded. No specialist has read any, so all still need review.
- **AI use is visible:** 75 papers (7.5%) mention AI, machine learning or formal proof, and about 25 of them say Lean or an AI system helped with the work. The keyword list in `config.py` finds only 42 of the 75, because it misses words such as "Lean" alone, "GPT" and "neural quantum states". The market map's AI share was therefore too low.
- **Wider AI keywords (2026-12-16):** the list now finds 59 of the 75, with 3 extra matches. Most institutions' AI share rose by 1 to 3 points: Perimeter from 1.8% to 2.4%, MIT from 11.2% to 12.5% and KITP unchanged at 3.2%. These replace the step 4 figures. Claude's yes or no per paper will be used for the person score.
- **Ratings are noisy:** between two prompt versions, the same paper sometimes changed its heavy-calculation rating by 1 or its Theo fit. Most ratings are 1 (483) or 2 (419).
- **Length:** 137 hooks run over the 35-word limit, up to 44 words.
- **The 5 blanks:** Claude added an extra closing brace. The code now removes it, and a rerun filled them in for $0.04, so all 1,000 are written.

### Found in step 8: pilot scores

Built on 2026-12-16 for Perimeter, MIT and KITP, from the 237 hook papers that have an author at one of them.

| Rank | Account | Score | Points |
| --- | --- | --- | --- |
| 1 | MIT | 70.0 | 70.0 of 100 |
| 2 | Perimeter | 57.6 | 46.1 of 80; grants not scored |
| 3 | KITP | 32.9 | 32.9 of 100 |

- **Scores are provisional.** Density, grants and AI interest are scaled against the best account in the run, so they will change with all 25.
- **MIT takes 18 of the 20 people cards.** The account score is worth up to 25 points, and MIT has the most papers and AI mentions. The weights are the brief's and have not been tuned.
- **IAIFI is shared.** Matthew Schwartz (Harvard) and Fabian Ruehle and James Halverson (Northeastern) are counted under MIT only through IAIFI. Their cards show the home university, with MIT as the account.
- **AI shares from fewer than 20 abstracts are not scored.** Otherwise ICERM's 50%, from 6 papers, would set the scale for everyone.
- **Conference grants** stay in the feed but don't count in the account score or the why-now override.
- **Grants are matched to people** by name and institution, ignoring initials, and include co-investigators.
- **"Most active groups" uses OpenAlex topics,** because the data has no group membership.
- **Papers used:** `--hooks N` sets how many. Without it, a run uses the latest 7 days and sends any new papers to Claude.

### Found in step 9: all 25 institutions

Run on 2026-12-16 with the 1,000 saved hook papers. It made no Claude calls.

| Rank | Account | Score | Rank by raw points |
| --- | --- | --- | --- |
| 1 | SLAC | 68.5 | 3 |
| 2 | Stanford | 64.4 | 1 |
| 3 | Waterloo | 64.3 | 6 |
| 4 | McGill | 62.0 | 8 |
| 5 | Los Alamos | 61.7 | 9 |
| 10 | Perimeter | 56.1 | 14 |
| 16 | MIT | 49.9 | 7 |

- **SLAC's first place is not a sales signal.** It has the highest AI share (21.5%), and its counts include experimental particle physics and optics. Its missing grant data is also rescaled away.
- **Rescaling favors accounts with no grant data.** Nine of the top 11 have none. A gap is treated as if the account would have done as well on grants as on everything else.
- **Stanford is the most robust leader:** 1st on raw points, 2nd rescaled, and 3rd if grants are ignored for everyone.
- **People cards cover 10 accounts,** with at most 4 each (`CARDS_PER_ACCOUNT`). The limit moved only one person out. Nobody's first account is Perimeter.
- **No card has a warm route or a recent grant.** None of the six warm-route people had a paper in the pool. The two researchers with non-conference grants in the past 60 days (Ziquan Zhuang, Stanford; Aaron Calderon, Berkeley) didn't either, so they appear only in the trigger feed.
- **51 applied papers are not used to pick people,** because their main arXiv category is applied or experimental (`APPLIED_CATEGORIES`). One ship hull paper filed under pure math is excluded by name.
- **"Likely PI" is generous.** It needs only 10 years since a first paper and 30 works, so some senior postdocs get it.
- **v1 idea:** count theory papers only, by arXiv category, so labs and large universities are compared fairly.

### Found in step 10: what to present

- **29 of the 1,000 papers say AI or Lean did part of the work,** and 9 more respond to results claimed by AI labs. Each was read and quoted in `data/ai_workflow_papers.csv`. They appear in a sixth tab, `ai_workflow`, which the brief didn't ask for. It doesn't change any score.
- **Combinatorics has the highest rate** (9 of 143, against 20 of 857 elsewhere; one-sided Fisher p = 0.015), but the brief scores it lowest. The comparison was made after seeing the data, so treat it as a hint.
- **The AI score is too broad.** Of the 75 papers flagged as mentioning AI, 29 used AI or Lean in the work.
- **Two accounts are missing.** UCLA and Brown hold about half of the $4.5M in AI-for-math awards, but are covered only through IPAM and ICERM.
- `output/REPORT.html` holds what was built and the insights to present, and `output/WALKTHROUGH.md` holds the method and limits. Neither syncs.

### Checked against Theo's own pages, 2026-12-16

Sources: firstprinciples.com/theo, /solutions/academic, /solutions/national-labs, the 2026-10-16 launch post, and conjecture.firstprinciples.com/about.

- **Confirmed:** verification, literature search and shared group knowledge are all real Theo uses. Heavy calculation is a fair signal, because Theo checks derivations step by step.
- **Combinatorics is scored too low.** Theo Conjecture covers graph theory, hypergraphs and additive combinatorics. It also covers quantum information, quiver gauge theories and brane tilings.
- **Missing uses:** computation (Python, SageMath, Wolfram) and conjecture generation.
- **Mentioning AI is not the same as using it.** Only AI or Lean use in the work points to Theo's verification.
- **Room to expand is too narrow.** It gives universities 0, but Theo's academic page says to start with one lab, group or department and expand.
- **Group knowledge can't be seen in an abstract.** It leads Theo's academic pitch, so it needs another signal, such as group size or turnover.
- **Lean is unclear.** The product page says it works now; the launch post says it is in development.
- No scores were changed. A trial with combinatorics at 15 points, and AI points only for use in the work, replaced 10 of the 20 people cards.

### Scoring changes, 2026-12-16 (approved by Siri)

1. **Combinatorics gets 15 points,** up from 10.
2. **A person gets AI points only if AI or a proof assistant did part of the work.** The check is in `data/ai_workflow_papers.csv`, which now lists all 75 flagged papers. A new paper that mentions AI earns nothing until someone adds it there, and its note says so.
3. **Universities get the 10 points for room to expand.** Every account now has them, so they no longer separate accounts.

Results: 17 of the 20 people cards used AI or Lean in the work, up from 10. Waterloo is now first (76.8), then McGill and Stanford, and Perimeter is 17th. Waterloo and McGill have no grant data, so the top of the ranking is still not a finding. These results replace the tables under step 9.

## 3. Files

```
run_v0.py               runs every step; --pilot (3 institutions) or --all
requirements.txt        requests, pandas, openpyxl, python-dotenv, anthropic
scanner/
  config.py             dates, subfields, score weights, AI terms, limits
  http_cache.py         cache, per-host pacing, contact-detail filter, cost log
  institutions.py       ROR and OpenAlex IDs, parents, confidence
  fp_people.py          FirstPrinciples author candidates and co-authors
  market_map.py         authors and works by institution and subfield
  papers.py             arXiv pull and OpenAlex matching
  grants.py             NSF awards and the NSERC manual file
  hooks.py              one Claude call per kept paper
  scoring.py            account and person scores, with each component shown
  outputs.py            workbook, CSVs, Perimeter brief, walkthrough
tests/                  offline tests using small invented samples
data/nserc_manual.csv   headers only, for Siri to fill in
```

`targets.csv` and `fp_researchers.csv` will be updated with IDs, confidence and notes. Tests use Python's built-in `unittest`, so there are no extra dependencies.

## 4. Build order and tests

Each step ends with its tests passing, `PROGRESS.md` updated, and a commit and push.

The pilot uses **Perimeter** (needed for the brief, no NSF data), **MIT** (large, with NSF grants) and **KITP** (an institute inside a university). Together they cover the hardest cases.

| Step | Build | Test before moving on |
| --- | --- | --- |
| 1 | Config, cache and cost log | A repeat call uses the cache. No key or contact detail reaches disk. arXiv calls are at least 3 seconds apart. |
| 2 | Institution matching for all 25 | Every known problem in section 2 resolves correctly. **You review the table.** |
| 3 | FirstPrinciples authors and co-authors | Each candidate shows its evidence. **You confirm the IDs**; only high confidence creates a warm route. |
| 4 | Market map, pilot | Work counts match OpenAlex's own totals. I check 10 authors by hand. |
| 5 | arXiv papers, pilot | Match rate reported by paper age. Unmatched and dropped papers are counted. |
| 6 | NSF grants, pilot | Award totals match the API. I open 5 awards on nsf.gov and compare. |
| 7 | Claude hooks, pilot | Run 10 papers first. **You read those 10** before I run the rest. Invalid JSON is retried once, then left blank with a note. |
| 8 | Scores and all five tabs, pilot | Components add up to the total, with no score above 100. Every row has a source link, and every blank has a note. |
| 9 | All 25 institutions | Check cost and paper count before calling Claude. Review the top 20 for obvious mistakes. |
| 10 | Walkthrough and clean-clone run | A fresh clone runs end to end, and a second run makes no new paid calls. The code avoids platform-specific paths, but **you would need to run it on Cortana** to confirm Windows. |

Steps 5 and 6 come before scoring because the account score needs grants and warm routes.

## 5. Cost and limits

- **OpenAlex:** list calls cost $0.0001, text searches $0.001, and single-record lookups are free. A free key gives $1 a day. The market map should need a few hundred list calls, or a few cents. The run will stop at $0.80 a day.
- **arXiv:** the four categories had 1,440 papers in the past week, so about 15 calls at 100 per page. Metadata only, one connection, 3 seconds apart.
- **Claude:** only papers with a target-institution author and 15 or fewer authors are sent. I don't know that number yet. Step 7 will measure the cost per paper, and I'll give you the projected total before the full run.

## 6. Scoring details

**Subfield IDs, checked against OpenAlex:**

| ID | Subfield |
| --- | --- |
| 3106 | Nuclear and High Energy Physics |
| 2610 | Mathematical Physics |
| 3109 | Statistical and Nonlinear Physics |
| 3107 | Atomic and Molecular Physics, and Optics |
| 2607 | Discrete Mathematics and Combinatorics |
| 2602 | Algebra and Number Theory |
| 2608 | Geometry and Topology |

Both sets of weights in the brief add up to 100, so I'll keep them. My assumptions where the brief is silent:

- **Grants, 20 points:** scaled by number of relevant awards, not dollars, so one large institute award doesn't dominate.
- **AI interest, 15 points:** scaled against the highest account. Accounts with fewer than 20 abstracts are flagged as a small sample.
- **Warm routes, 15 points:** 5 points per distinct co-author, up to 15.
- **Heavy calculation, 15 points:** 5 points per level of Claude's 0–3 rating.
- **Likely PI:** first paper at least 10 years ago and at least 30 works. **Likely postdoc:** first paper 3 to 9 years ago. Everyone else is "unclear" and gets 0.
- **Several papers per person:** use the one with the highest heavy-calculation rating, then the newest.
- **NSF investigators:** matched to OpenAlex by name and institution. Uncertain matches stay in the feed but don't change a person's score.

## 7. Left for v1

- Automated NSERC grants, and DOE grants to universities (lab awards were added on 2026-12-16, see below)
- General relativity and quantum many-body subfields
- Affiliations for papers OpenAlex hasn't processed
- Weights tuned on real discovery conversations
- A way to sync outputs between machines

## National labs, added 2026-12-16

Siri asked for proper lab data, because the report had one sentence on labs.

- **Cause:** the brief's four arXiv categories leave out hep-ph, hep-lat and nucl-th, where most lab theorists publish. The main scan's categories cover 25 of 89 theory papers at SLAC and 4 of 37 at TRIUMF.
- **Fix:** `scanner/labs.py` reads 12 months of theory and math papers from 13 labs. Five are on the target list. The other eight are for comparison and aren't accounts.
- **Result:** 13 papers where AI was built, used or credited in the research. Fermilab has 5, Lawrence Berkeley 4 and Los Alamos 2. Some papers count for more than one lab.
- **Funding:** 358 active lab awards from the Energy Department's public search. 25 are marked relevant: 9 for AI reasoning or scientific code, 3 for checking correctness and 13 for theory. The marks are in `data/doe_lab_awards.csv`.
- **Not changed:** account scores, people cards and the discovery list. Universities haven't been read in the extra categories, so adding labs alone would be unfair.
- **Decision for Siri:** add Lawrence Berkeley and Argonne to `data/targets.csv`?
