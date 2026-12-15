# Build brief: research signal scanner v0

## Why this exists

FirstPrinciples needs a playbook for selling Theo to math and theoretical physics groups. The scanner is the instrument behind it. It answers four questions the playbook has to settle:

1. **Where is the market?** How many active researchers there are, by subfield and institution.
2. **When will someone buy?** Dated triggers: new grants, new groups, programs starting.
3. **How do we get in?** Warm routes through FirstPrinciples' researchers and their co-authors.
4. **What do we say?** A hook built on the person's own recent paper.

v0 is a small-scale demo of all five outputs. It goes to an interview, not to production.

## Inputs

- `data/targets.csv`: 25 institutions with country, proposed tier and notes. ROR IDs are blank. Resolve each one with the ROR API (https://api.ror.org), and record the match and your confidence. Some institutes sit inside a university (IPAM at UCLA, KITP at UCSB, ICERM at Brown, the Simons Center at Stony Brook, PIMS at UBC). Authors often list only the parent university, so record the parent's ROR ID too, in `parent_ror_id`.
- `data/fp_researchers.csv`: FirstPrinciples people who may publish, plus one known Theo-related author. Find each one's OpenAlex author ID. Names are ambiguous, so confirm through the affiliation history, and mark `confidence` as high, medium or low. Use only high-confidence IDs for warm routes, and list the rest for Siri to confirm.

## Step 1: Market map

- Use OpenAlex works from the past 12 months, filtered by institution (using both the institute's and the parent's ROR IDs).
- Subfields: look up the exact OpenAlex subfield IDs for these, and record the mapping in `PLAN.md`:
  - Nuclear and High Energy Physics
  - Mathematical Physics
  - Statistical and Nonlinear Physics
  - Atomic and Molecular Physics, and Optics (where much quantum information work sits; check this)
  - Discrete Mathematics and Combinatorics
  - Algebra and Number Theory
  - Geometry and Topology
- For each institution and subfield, count distinct active authors and works.
- **Account score (out of 100). These are starting weights, so keep them in one config dict:**
  - Research density in priority subfields: up to 30, scaled against the maximum across accounts
  - Grants in the past 18 months (from Step 3): up to 20
  - AI or formal-proof interest, meaning the share of recent abstracts that mention AI, machine learning, Lean or formal proof: up to 15
  - Warm routes, meaning target-institution authors who co-authored with a high-confidence FirstPrinciples person: up to 15
  - Location: Canada 10, US 5
  - Room to expand, meaning an institute or department-wide buyer is noted in targets.csv: 10
  - Competing program, such as the DeepMind AI for Math Initiative: a flag column only, with no points

## Step 2: Papers and warm routes

- Pull new arXiv submissions from the past 7 days in **quant-ph, hep-th, math-ph and math.CO**, at no more than 1 request every 3 seconds.
- Match each paper to OpenAlex, by DOI or arXiv ID where possible and otherwise by an exact title match. Keep papers with at least one author at a target institution.
- Skip papers with more than 15 authors, which are usually large collaborations.
- Warm routes: for each high-confidence FirstPrinciples person, pull their co-authors from OpenAlex. Flag any target-institution author who has co-authored with them.

## Step 3: Grants (triggers)

- **NSF:** use the public award API to find awards in the past 18 months to US targets, in mathematical sciences or theoretical physics programs. Record the PI, title, amount, start date, end date and program.
- **NSERC:** don't automate this in v0. Create `data/nserc_manual.csv` with the right columns so Siri can fill in the top 5 Canadian accounts by hand.
- Every grant becomes a row in `trigger_feed`: date, type, institution, person, one-line summary and source URL.

## Step 4: Scoring and hooks

**Person score (out of 100). These are starting weights:**
- Works at a top-tier account: up to 25, from the account score
- Subfield priority: quant-ph, hep-th and math-ph 15; math.CO 10
- Heavy calculation (Claude's 0–3 rating of the abstract): up to 15
- Decision role, estimated from OpenAlex works count and first publication year: likely PI 15, likely postdoc 8. Label it an estimate.
- Warm route: co-author of a FirstPrinciples person 15
- Mentions AI tools or Lean: 10
- Active lately, with 2 or more works in 6 months: 5
- **Why-now override:** anyone with a dated trigger in the past 60 days goes to the top of the list.

**Claude call, one per paper, using the model from `CLAUDE_MODEL`.** Send the title, abstract, categories and arXiv comments. Return JSON with these fields:
- `heavy_calc` (0–3) and `heavy_calc_reason` (one sentence)
- `mentions_ai_or_formal` (true or false)
- `hook`: one plain-language line on what the paper does, which a specialist would recognize as accurate. No flattery.
- `theo_fit`: one of `verification`, `literature_mapping` or `group_memory`, plus one sentence on why

## Step 5: Outputs

- **people_cards** columns: rank, name, institution, likely role, subfield, paper title, arXiv link, hook, theo_fit, warm_route (the FirstPrinciples person and the shared paper), triggers, person_score, needs_review, notes
- **account_brief_perimeter:** size and density by subfield, the most active groups, grants, warm routes, AI-interest share, recent papers, decision-maker roles to identify (named only if publicly listed), competing programs, and open questions
- **discovery_list:** 15 people spread across at least 4 subfields, 3 countries or institution types, and mixed career stages, each with one sentence on why they're worth learning from
- **WALKTHROUGH.md:** see CLAUDE.md

## Definition of done

- `python run_v0.py` runs end to end from a clean clone with a filled-in `.env`, and stays inside the free OpenAlex budget.
- The workbook has all 5 tabs, every row has a source link, and blanks are explained in `notes`.
- `PLAN.md` lists any assumptions you made and what you'd change for v1.

## Implementation notes (leads to check, not facts)

- **ROR:** the v2 API has an affiliation matcher (`/v2/organizations?affiliation=<name>`) that marks its best match as `chosen`. Use that for confidence.
- **OpenAlex institutions:** look one up by ROR with `/institutions/ror:<id>`. To count works at an institution, including its sub-units, filter on `authorships.institutions.lineage:<OpenAlex ID>`.
- **OpenAlex subfields:** the IDs appear to follow ASJC codes. The likely ones are 3106 Nuclear and High Energy Physics, 2610 Mathematical Physics, 3109 Statistical and Nonlinear Physics, 3107 Atomic and Molecular Physics and Optics, 2607 Discrete Mathematics and Combinatorics, 2602 Algebra and Number Theory, and 2608 Geometry and Topology. Check each name against `/subfields/<id>` and stop if any doesn't match.
- **arXiv to OpenAlex:** arXiv papers have DataCite DOIs in the form `10.48550/arxiv.<id>`, so filter OpenAlex works by that DOI. Brand-new preprints may not be in OpenAlex yet. Count them and report it, but don't guess.
- **Author seniority:** OpenAlex `counts_by_year` only goes back about 10 years, so treat career length as a capped estimate.
- **AI mentions:** OpenAlex stores abstracts as an inverted index, so rebuild the text before searching for terms.
- **NSF:** the award API is at `api.nsf.gov/services/v1/awards.json`. Check the parameter names for awardee, start-date range, printed fields and paging in NSF's docs before writing code. Filter on program name for math and theory programs.
- **Caching:** cache every response under `cache/`, keyed by URL, with the API key left out of the key. Pace requests per host: arXiv every 3 seconds, the others gently.
