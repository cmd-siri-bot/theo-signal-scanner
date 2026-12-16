# Research signal scanner

An interview prototype for FirstPrinciples (Theo). It maps the math and theoretical physics market and flags who to talk to, when, and through whom.

- `BRIEF.md`: what to build
- `CLAUDE.md`: rules for Claude Code
- `KICKOFF.md`: prompts to paste into Claude Code, and per-machine setup
- `PROGRESS.md`: where the build is up to, updated every session

## Run it

You need Python 3.11 or later, and a `.env` file copied from `.env.example` with your keys filled in.

1. `python -m venv .venv`
2. Activate it: `source .venv/bin/activate` on a Mac, or `.venv\Scripts\activate` on Windows
3. `pip install -r requirements.txt`
4. `python run_v0.py`

The workbook and a CSV of each tab are saved in `output/`. Responses are saved in `cache/`, so a second run is fast and nearly free.

| Command | What it does |
| --- | --- |
| `python run_v0.py` | All 25 institutions, with the latest 7 days of papers. Claude costs about $0.007 per new paper |
| `python run_v0.py --pilot --hooks 10` | A quick test on 3 institutions. Takes about 4 minutes and costs under 10 cents. Of the 10 papers, only those from the 3 institutions are used, so the people tabs will be nearly empty |
| `python run_v0.py --as-of 2026-12-15 --hooks 1000` | The version used for the insights. Free with the saved cache, or about $7 without it |

The `ai_workflow` tab comes from `data/ai_workflow_papers.csv`, a list of papers checked by reading their abstracts and comments. It only shows papers that are in the current run.

The `national_labs` and `lab_leads` tabs are built only when all 25 institutions run. They use three files:

- `data/labs.csv`: the 13 labs covered
- `data/lab_ai_papers.csv`: lab papers checked by reading. A run prints any new theory paper that mentions AI and isn't listed
- `data/doe_lab_awards.csv`: active awards from the US Energy Department. To refresh it, open the [award search](https://pamspublic.science.energy.gov/WebPAMSExternal/Interface/Awards/AwardSearchExternal.aspx), set Award Type to Laboratory Award, export to Excel, and run `python -m scanner.labs path/to/export.xlsx`. Themes already set are kept
