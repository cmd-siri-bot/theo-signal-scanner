"""Every date window, score weight, search term and limit, in one place."""

import calendar
import os
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CACHE_DIR = ROOT / "cache"
OUTPUT_DIR = ROOT / "output"

# Must match rows in data/targets.csv.
PILOT_INSTITUTIONS = [
    "Perimeter Institute for Theoretical Physics",
    "Massachusetts Institute of Technology (IAIFI)",
    "Kavli Institute for Theoretical Physics",
]

# OpenAlex subfield IDs, checked against /subfields/<id> on 2026-12-15.
SUBFIELDS = {
    "3106": "Nuclear and High Energy Physics",
    "2610": "Mathematical Physics",
    "3109": "Statistical and Nonlinear Physics",
    "3107": "Atomic and Molecular Physics, and Optics",
    "2607": "Discrete Mathematics and Combinatorics",
    "2602": "Algebra and Number Theory",
    "2608": "Geometry and Topology",
}

ARXIV_CATEGORIES = ["quant-ph", "hep-th", "math-ph", "math.CO"]

# Starting weights from BRIEF.md. Each set adds up to 100.
ACCOUNT_WEIGHTS = {
    "research_density": 30,
    "grants": 20,
    "ai_interest": 15,
    "warm_routes": 15,
    "location": 10,
    "room_to_expand": 10,  # Theo can start with one lab, group or department and expand, so universities count
}
PERSON_WEIGHTS = {
    "account": 25,
    "subfield": 15,
    "heavy_calc": 15,
    "decision_role": 15,
    "warm_route": 15,
    "uses_ai": 10,  # AI or a proof assistant did part of the work, checked by reading the listing
    "active_lately": 5,
}
LOCATION_POINTS = {"CA": 10, "US": 5}
CATEGORY_POINTS = {"quant-ph": 15, "hep-th": 15, "math-ph": 15, "math.CO": 15}
ROLE_POINTS = {"likely PI": 15, "likely postdoc": 8, "unclear": 0}

CARDS = 20
CARDS_PER_ACCOUNT = 4  # so one strong account can't fill the list

# Papers whose main arXiv category is applied or experimental. They reach us through a
# cross-listing (ship hulls under math-ph, for example) and are not used to pick people.
APPLIED_CATEGORIES = ("physics.", "q-bio.", "q-fin.", "econ.", "eess.", "cond-mat.soft", "cond-mat.mtrl-sci",
                      "cs.CE", "cs.AR", "cs.LG", "stat.ML", "nucl-ex", "hep-ex", "astro-ph.SR")
# Single papers left out after reading the people cards, with the reason.
OFF_TOPIC_PAPERS = {"2610.12870": "ship hull engineering, filed by its authors under math.AP"}

MAX_AUTHORS = 15  # papers with more are treated as large collaborations

# Only these OpenAlex types count as research. "other" is left out because it
# includes Perimeter's recorded talks, which credit visiting speakers to Perimeter.
RESEARCH_TYPES = ["article", "preprint", "conference-paper", "review", "book-chapter", "book"]

# Both topics sit inside Atomic and Molecular Physics, and Optics.
QUANTUM_TOPICS = {
    "T10020": "Quantum Information and Cryptography",
    "T10682": "Quantum Computing Algorithms and Architecture",
}

# Units OpenAlex files under a target that would distort its count.
EXCLUDED_UNITS = {
    "Massachusetts Institute of Technology (IAIFI)": {"I4210122954": "MIT Lincoln Laboratory"},
    "Harvard University": {"I4210160315": "IAIFI, a shared institute counted under MIT"},
}
# Units worth showing on their own row.
SHOWN_UNITS = {
    "Massachusetts Institute of Technology (IAIFI)": {
        "I4210160315": "NSF AI Institute for Artificial Intelligence and Fundamental Interactions"},
}

PAPER_DAYS = 7  # length of the recent-papers window
MIN_MATCH_RATE = 0.9  # the window ends on the latest day OpenAlex covers this well

MIN_ABSTRACTS = 20  # below this, an AI-interest share is flagged as a small sample

# Case matters in the first pattern: "lean" is an ordinary word, and "LLM" in string
# theory usually means Lin-Lunin-Maldacena geometry. "OpenAI" is left out because most
# abstracts that name it cite its results and don't use AI.
AI_PATTERNS = [
    re.compile(r"\bAI\b|\bLLMs\b|\bLLM-(?:based|driven|generated|assisted)|\bLean\b|\b(?:Chat)?GPT\b"),
    re.compile(
        r"\b(?:artificial intelligence|machine[- ]learn(?:ing|ed)|deep learning"
        r"|reinforcement learning|neural[- ](?:networks?|quantum states?|operators?|decoders?)"
        r"|(?:large )?language[- ]models?|diffusion models?|mathlib"
        r"|formal proofs?|formally verified|formal verification"
        r"|proof assistants?|autoformali[sz]ation)\b",
        re.IGNORECASE,
    ),
]

# Seconds between requests to the same host. arXiv's terms require 3.
MIN_INTERVAL = {"export.arxiv.org": 3.0}
DEFAULT_INTERVAL = 0.25

# Stop well before OpenAlex's free $1 a day runs out.
OPENALEX_DAILY_STOP_USD = 0.80

# US dollars per million tokens, (input, output), from platform.claude.com on 2026-12-15.
CLAUDE_PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}
CLAUDE_RUN_STOP_USD = 10.00
CLAUDE_WORKERS = 8
HOOK_MAX_WEEKS = 26  # how far back to look for more papers to write hooks for


def months_before(day: date, months: int) -> date:
    """Go back whole calendar months, clamping to the end of short months."""
    index = day.year * 12 + day.month - 1 - months
    year, month = index // 12, index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


@dataclass(frozen=True)
class Windows:
    """Date windows, all counted back from one as-of date."""

    as_of: date

    @property
    def market_start(self) -> date:
        return months_before(self.as_of, 12)

    @property
    def grants_start(self) -> date:
        return months_before(self.as_of, 18)

    @property
    def active_start(self) -> date:
        return months_before(self.as_of, 6)

    @property
    def why_now_start(self) -> date:
        return self.as_of - timedelta(days=60)


@dataclass(frozen=True)
class Settings:
    """Values from .env. Keys are kept out of repr so they can't be printed."""

    openalex_api_key: str = field(default="", repr=False)
    anthropic_api_key: str = field(default="", repr=False)
    claude_model: str = ""
    contact_email: str = field(default="", repr=False)


def load_settings(env_path: Path = ROOT / ".env") -> Settings:
    """Read .env. A variable set in the environment wins over the file."""
    values = dotenv_values(env_path) if env_path.exists() else {}

    def read(name: str) -> str:
        return (os.environ.get(name) or values.get(name) or "").strip()

    return Settings(
        openalex_api_key=read("OPENALEX_API_KEY"),
        anthropic_api_key=read("ANTHROPIC_API_KEY"),
        claude_model=read("CLAUDE_MODEL"),
        contact_email=read("CONTACT_EMAIL"),
    )
