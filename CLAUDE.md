# Research signal scanner (v0)

Siri Rama is building this as an interview prototype for a business development role at FirstPrinciples, which makes Theo, an AI platform for R&D teams. The target market is math and theoretical physics researchers at North American universities, research institutes and national labs.

The full spec is in `BRIEF.md`. Read it before writing any code.

## What v0 must produce

A single Excel workbook at `output/scanner_v0.xlsx`, one tab per output, plus a CSV copy of each tab:

1. `market_map`: active researchers by target institution and subfield over the past 12 months, with a ranked account score
2. `account_brief_perimeter`: one full account brief for Perimeter Institute
3. `trigger_feed`: dated triggers, meaning grants in the past 18 months and new papers in the past 7 days
4. `people_cards`: the top 20 researchers by person score, each with a paper hook and a warm route if one exists
5. `discovery_list`: 15 researchers spread across subfields and career stages, chosen for learning rather than selling

Also write `output/WALKTHROUGH.md`: what went in, what came out, what surprised you, what the scoring got wrong, and what to fix next.

## Hard rules

- **arXiv:** use metadata only (title, abstract, authors, categories, comments). Never download or store PDFs or full text. Make at most one request every 3 seconds, over a single connection. Terms: https://info.arxiv.org/help/api/tou.html
- **OpenAlex:** an API key is required and the free tier allows about $1 of usage per day. Cache every response on disk under `cache/`, so a rerun doesn't spend the budget again. Pricing: https://help.openalex.org/access/pricing/
- **NSF awards:** use the public award search API. Read its documentation first, and don't guess parameter names.
- **No outreach:** send no email or message of any kind. Store no email addresses or phone numbers.
- **People data:** only professional information that researchers publish themselves (name, institution, papers, grants). No LinkedIn and no scraping of personal pages.
- **Secrets:** API keys live in `.env`, which is git-ignored. Never print keys or commit them.
- **Claude hooks:** every hook must be accurate to the abstract. Mark each one `needs_review = TRUE`. A person reads all of them before anything is used.
- **Don't fabricate.** If a field can't be found, leave it blank and record why in a `notes` column.

## Conventions

- Python 3.11 or later. Keep dependencies minimal: requests, pandas, openpyxl, python-dotenv, anthropic.
- Use one module per step under `scanner/`, plus a `run_v0.py` entry point that runs every step in order and resumes from the cache.
- Log the number of API calls and the estimated cost to the console at the end of each run.
- Read the model name from `CLAUDE_MODEL` in `.env`.

## Working across two machines

Siri works on a Mac and on a Windows PC called Cortana. The repo is the only thing that syncs, so:

- **Start every session** with `git pull`, then read `PROGRESS.md`.
- **End every session**, and every finished step, by updating `PROGRESS.md` (done, in progress, next, blockers), then commit and push.
- Make the code run on both macOS and Windows: use `pathlib` for paths, no shell-specific scripts, and `python -m venv .venv` for the environment.
- `.env`, `cache/` and `output/` never sync. Each machine has its own `.env`. A fresh machine rebuilds the cache on its first run.

## Before you start

1. Read `BRIEF.md`, `data/targets.csv` and `data/fp_researchers.csv`.
2. Write a short plan and list any open questions in `PLAN.md`.
3. Build and test on 3 institutions first, then scale up to all 25.
