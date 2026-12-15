# Kickoff: paste these into Claude Code

## First session (any machine)

```
Read CLAUDE.md, BRIEF.md and PROGRESS.md. Then write PLAN.md: the module layout, the order you'll build in,
how you'll test each step without spending the OpenAlex budget, and any questions for me. Don't write code
until I approve the plan. When we're done today, update PROGRESS.md, commit and push.
```

## Picking up on the other machine

```
git pull, then read PROGRESS.md and PLAN.md, and continue from "Next". Tell me what you're about to do first.
```

## One-time setup per machine

1. Clone the repo, open a terminal in the repo folder, and run `claude`.
2. Copy `.env.example` to `.env` and paste in your keys. Never commit `.env`.
3. Let Claude Code create the virtual environment and install dependencies. It should use `python -m venv .venv`.
