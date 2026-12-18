"""Canadian federal grants and contributions to the industry labs.

Source: Open Government Licence "Proactive Disclosure: Grants and Contributions"
(open.canada.ca dataset 432527ab-7aac-45b5-81d6-7597107a7013). The CSV is about 2.4 GB, so it is
streamed once and only rows whose recipient matches a lab are kept (cache/grants_ca_filtered.json).
Schema: https://open.canada.ca/data/recombinant-published-schema/grants.json
Match labels follow industry_awards: exact, likely, or check (check rows are not counted).
"""

import csv
import io
from datetime import date, timedelta

import requests

from scanner import config
from scanner.http_cache import read_json, write_json
from scanner.industry_awards import classify, load_aliases, _write, OUT_DIR
from scanner.industry_boards import load_targets, name_core, norm

URL = ("https://open.canada.ca/data/dataset/432527ab-7aac-45b5-81d6-7597107a7013/resource/"
       "1d15a62f-5656-49ad-8c88-f40ce689d831/download/grants.csv")
CACHE = config.CACHE_DIR / "grants_ca_filtered.json"
KEEP = ["ref_number", "recipient_legal_name", "recipient_operating_name", "recipient_province",
        "prog_name_en", "owner_org_title", "agreement_value", "agreement_start_date",
        "agreement_title_en", "description_en"]
csv.field_size_limit(10_000_000)


def lab_keys(labs: list[str]) -> dict:
    """Normalised leading words per lab, used to pick candidate rows during streaming."""
    return {lab: " ".join(name_core(lab)) for lab in labs}


def stream_filter(labs: list[str]) -> list[dict]:
    keys = lab_keys(labs)
    out = []
    with requests.get(URL, stream=True, timeout=120, headers={"User-Agent": "research-signal-scanner/0.1"}) as r:
        r.raise_for_status()
        lines = (line.decode("utf-8-sig", "replace") for line in r.iter_lines())
        for row in csv.DictReader(lines):
            names = norm((row.get("recipient_legal_name") or "") + " | " + (row.get("recipient_operating_name") or ""))
            for lab, key in keys.items():
                if key and key in names:
                    out.append({"lab": lab, **{k: row.get(k) for k in KEEP}})
    return out


def run(as_of: date | None = None) -> list[dict]:
    as_of = as_of or date.today()
    labs = [t["name"] for t in load_targets()]
    cached = read_json(CACHE)
    if cached is None:
        cached = stream_filter(labs)
        write_json(CACHE, cached)
    start = (as_of - timedelta(days=365 * 5)).isoformat()
    # Each amendment is its own row holding the whole agreement's value, so keep one per reference.
    best = {}
    for r in cached:
        key = (r["lab"], r["ref_number"])
        value = float(r["agreement_value"] or 0) if (r["agreement_value"] or "").replace(".", "", 1).isdigit() else 0.0
        if key not in best or value > best[key][0]:
            best[key] = (value, r)
    rows = []
    for _, r in (v for v in best.values()):
        recipient = r["recipient_legal_name"] or r["recipient_operating_name"] or ""
        label = classify(r["lab"], recipient)
        try:
            amount = float(r["agreement_value"] or 0)
        except ValueError:
            amount = 0.0
        rows.append({"name": r["lab"], "recipient": recipient, "program": r["prog_name_en"],
                     "department": r["owner_org_title"], "amount": amount, "start_date": r["agreement_start_date"],
                     "province": r["recipient_province"], "title": r["agreement_title_en"],
                     "match": label, "counted": label in ("exact", "likely") and (r["agreement_start_date"] or "") >= start,
                     "description": (r["description_en"] or "")[:500]})
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    _write(OUT_DIR / "grants_ca.csv", rows)
    return rows
