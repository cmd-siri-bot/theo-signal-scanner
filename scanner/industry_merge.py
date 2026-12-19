"""Join boards, jobs, US awards and Canadian grants onto the 70 industry labs.

Output: a `prospects` table (all labs, every signal, with notes where a signal is missing) and
a `top25` table: the labs to build an outreach strategy around. The selection score is a
tie-breaker for choosing 25, not a published ranking. Every number is labelled by where it
came from; matches that a person hasn't confirmed are counted but flagged in `review_flags`.
"""

import csv
import math
from datetime import date, timedelta

from scanner import config
from scanner.industry_boards import load_targets

DIR = config.OUTPUT_DIR / "industry"
MAX_PER_SECTOR = 8
TOP_N = 25


def read(name: str) -> list[dict]:
    path = DIR / name
    if not path.exists() or path.stat().st_size == 0:
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def build(as_of: date | None = None) -> tuple[list[dict], list[dict]]:
    as_of = as_of or date.today()
    recent_cut = (as_of - timedelta(days=365)).isoformat()
    boards = {r["name"]: r for r in read("boards.csv")}
    jobs = {r["name"]: r for r in read("jobs_summary.csv")}
    awards = {r["name"]: r for r in read("awards_summary.csv")}
    ca = {}
    for r in read("grants_ca.csv"):
        if r["counted"] == "True":
            c = ca.setdefault(r["name"], {"n": 0, "usd": 0.0, "latest": "", "top": ("", 0.0)})
            c["n"] += 1
            c["usd"] += num(r["amount"])
            c["latest"] = max(c["latest"], r["start_date"] or "")
            if num(r["amount"]) > c["top"][1]:
                c["top"] = (f"{r['program']} ({r['start_date']})", num(r["amount"]))
    ca_flags = {}
    for r in read("grants_ca.csv"):
        if r["match"] == "likely" and r["counted"] == "True" and r["name"] in ("Photonic", "Shell", "KLA"):
            ca_flags[r["name"]] = True

    rows = []
    for t in load_targets():
        n = t["name"]
        b, j, a, c = boards.get(n, {}), jobs.get(n, {}), awards.get(n, {}), ca.get(n, {"n": 0, "usd": 0.0, "latest": "", "top": ("", 0)})
        flags, notes = [], []
        roles = j.get("theory_roles_open", "")
        if roles == "":
            notes.append(j.get("notes") or "jobs not checked: no board found")
        if num(a.get("unreviewed_matches")):
            flags.append(f"{a['unreviewed_matches']} possible award recipients unreviewed (matches.csv)")
        if a.get("capped") == "True":
            flags.append("US award count hit the search cap")
        if n in ca_flags:
            flags.append("Canadian grant names may include a different company")
        if num(a.get("us_awards_5y_count")) > 50 and num(a.get("research_awards_5y_count")) < 0.2 * num(a.get("us_awards_5y_count")):
            flags.append("mostly non-research awards")
        if n in ("NTT", "Photonic"):
            flags.append("name is generic: confirm the recipient is this company")
        rows.append({
            "name": n, "sector": t["sector"], "country": t["country"], "type": t["type"],
            "v0_score": t["score"], "theory_team": t["theory_team"], "ai_papers": t["ai_papers"],
            "deployment_need": t["deployment_need"],
            "ats": b.get("ats", ""), "board_status": b.get("status", ""),
            "theory_roles_open": roles, "intern_roles_open": j.get("intern_roles_open", ""),
            "newest_theory_posting": j.get("newest_theory_posting", ""),
            "us_research_awards_5y": a.get("research_awards_5y_count", ""),
            "us_research_usd_5y": a.get("research_awards_5y_total", ""),
            "us_all_awards_5y": a.get("us_awards_5y_count", ""),
            "latest_us_award": a.get("latest_award_date", ""),
            "us_awards_last_12m": a.get("awards_last_12m", ""),
            "us_agencies": a.get("top_agencies", ""),
            "ca_grants_5y": c["n"], "ca_grants_usd": round(c["usd"]), "ca_latest": c["latest"],
            "ca_biggest": c["top"][0],
            "review_flags": "; ".join(flags), "notes": "; ".join(notes),
        })
    for r in rows:
        r["selection_score"] = round(_score(r, recent_cut), 1)
        r["trigger"] = _trigger(r, recent_cut)
    return rows, _top(rows)


def _score(r: dict, recent_cut: str) -> float:
    money = num(r["us_research_usd_5y"]) + num(r["ca_grants_usd"])
    funding = min(30.0, math.log10(1 + money) / 9 * 30) if money else 0.0
    if num(r["us_awards_last_12m"]) or (r["ca_latest"] or "") >= recent_cut:
        funding += 8
    hiring = min(25.0, 8 * math.log2(1 + num(r["theory_roles_open"])))
    context = num(r["v0_score"]) * 0.25
    penalty = 10 if "mostly non-research awards" in r["review_flags"] else 0
    return funding + hiring + context - penalty


def _trigger(r: dict, recent_cut: str) -> str:
    bits = []
    if (r["ca_latest"] or "") >= recent_cut:
        bits.append(f"Canadian agreement started {r['ca_latest']}; largest in 5 years: {r['ca_biggest']}")
    if r["latest_us_award"] and r["latest_us_award"] >= recent_cut:
        bits.append(f"US award started {r['latest_us_award']}")
    if num(r["theory_roles_open"]):
        bits.append(f"{int(num(r['theory_roles_open']))} theory-type roles open (newest {r['newest_theory_posting'] or 'date unknown'})")
    return "; ".join(bits)


def _top(rows: list[dict]) -> list[dict]:
    picked, per_sector = [], {}
    for r in sorted(rows, key=lambda r: -r["selection_score"]):
        if per_sector.get(r["sector"], 0) >= MAX_PER_SECTOR:
            continue
        per_sector[r["sector"]] = per_sector.get(r["sector"], 0) + 1
        picked.append({**r, "why_selected": _why(r), "needs_review": True})
        if len(picked) == TOP_N:
            break
    return picked


def _why(r: dict) -> str:
    parts = []
    if num(r["us_research_awards_5y"]):
        parts.append(f"{r['us_research_awards_5y']} US research-type awards in 5 years (${num(r['us_research_usd_5y']) / 1e6:,.1f}M)")
    if num(r["ca_grants_5y"]):
        parts.append(f"{r['ca_grants_5y']} Canadian federal agreements (${num(r['ca_grants_usd']) / 1e6:,.1f}M)")
    if num(r["theory_roles_open"]):
        parts.append(f"{int(num(r['theory_roles_open']))} theory-type roles open now")
    if num(r["ai_papers"]):
        parts.append(f"{r['ai_papers']} AI-related papers (v0 data)")
    if not parts:
        parts.append(f"v0 score {r['v0_score']}; no hiring or funding signal found")
    return "; ".join(parts)


def write(rows, top) -> None:
    for name, data in (("prospects.csv", rows), ("top25.csv", top)):
        with (DIR / name).open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(data[0]))
            w.writeheader()
            w.writerows(data)


def add_to_workbook(rows, top) -> str:
    import pandas as pd
    from openpyxl import load_workbook
    path = config.OUTPUT_DIR / "scanner_v0.xlsx"
    mode = "a" if path.exists() else "w"
    kwargs = {"if_sheet_exists": "replace"} if mode == "a" else {}
    with pd.ExcelWriter(path, engine="openpyxl", mode=mode, **kwargs) as xw:
        pd.DataFrame(top).to_excel(xw, sheet_name="industry_top25", index=False)
        pd.DataFrame(rows).sort_values("selection_score", ascending=False).to_excel(xw, sheet_name="industry_prospects", index=False)
    return str(path)
