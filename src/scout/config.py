"""Every setting, threshold and secret lookup in one place.

Values marked "# VERIFY" are conservative defaults: check your real limits in Google AI Studio,
the Groq console and your Adzuna dashboard, then raise them. The app is correct at these values,
only slower.
"""

import os
from pathlib import Path
from typing import NamedTuple

import streamlit as st
from dotenv import load_dotenv
from streamlit.errors import StreamlitSecretNotFoundError

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# .env only fills variables the environment does not already set, giving the order
# st.secrets -> environment -> .env (section 22, alignment rule 4).
load_dotenv(PROJECT_ROOT / ".env", override=False)


def get_secret(name: str) -> str | None:
    """Return a secret from Streamlit secrets, then the environment (which includes .env)."""
    streamlit_value = _streamlit_secret(name)
    if streamlit_value:
        return streamlit_value
    return os.environ.get(name) or None


def _streamlit_secret(name: str) -> str | None:
    """Read st.secrets; outside a hosted app there is usually no secrets file, which is fine."""
    try:
        value = st.secrets.get(name)
    except StreamlitSecretNotFoundError:
        return None
    return str(value) if value else None


# --- Persistence (section 18) -------------------------------------------------------------
# "memory" keeps paused runs and preferences for one server lifetime. "postgres" is the
# optional upgrade, chosen together with the hosting decision.
PERSISTENCE = (get_secret("PERSISTENCE") or "memory").lower()
DATABASE_URL = get_secret("DATABASE_URL")

# --- Users and input (section 25 #7, #8) -------------------------------------------------
DEFAULT_USER_ID = "demo"  # used when nobody gives a name, so preferences still work in a demo
MAX_REQUEST_CHARS = 200  # longer requests are cut off, which limits abuse of a public link
OUTPUT_DIR = PROJECT_ROOT / "output"  # brief.json, brief.md and questions.md for each run
FIXTURE_DIR = PROJECT_ROOT / "tests" / "fixtures"  # saved Adzuna responses used by --offline

# --- Human in the loop --------------------------------------------------------------------
MAX_CLARIFY_ROUNDS = 2  # hard cap so a vague user can never loop the graph forever
MAX_QUESTIONS = 3  # the brief asks for 1-3 targeted questions
# Default for the plan-approval pause. Off unless the REQUIRE_PLAN_APPROVAL secret or
# environment variable is "true"; the CLI's --approve-plan overrides it for one run.
REQUIRE_PLAN_APPROVAL = (get_secret("REQUIRE_PLAN_APPROVAL") or "false").lower() == "true"

# --- Web app (section 17, section 18 operational notes) -----------------------------------
RUNS_PER_SESSION = 5  # new requests per browser session, so a public link can't drain free quota
# The typed "role, location". The option chips add at most about 75 characters, so the whole
# request stays under MAX_REQUEST_CHARS and is never cut.
REQUEST_FIELD_CHARS = 120
USER_NAME_MAX_CHARS = 40  # "Your name" is only a key for saved preferences

# --- Search plan (section 6 plan, section 19) ---------------------------------------------
MIN_TITLE_VARIANTS = 2
MAX_TITLE_VARIANTS = 4
DEFAULT_MAX_DAYS_OLD = 30  # default date range when the user does not give one
TARGET_COUNT = 200  # postings to aim for per run; enough for High confidence on most insights
CITY_DISTANCE_KM = 25  # search radius around a named city

# --- Broaden ladder (section 6 broaden) ---------------------------------------------------
MIN_CANDIDATES = 30  # fewer candidates than this means the evidence is thin, so broaden
MAX_BROADEN_RETRIES = 2  # hard cap on broaden rounds (invariant 4)
BROADEN_MAX_DAYS_OLD = {1: 60, 2: 90}  # date range per retry
BROADEN_DISTANCE_KM = 50  # wider radius used from retry 1
# Words dropped from titles on retry 1, so "Senior Data Analyst" also finds "Data Analyst".
SENIORITY_WORDS = (
    "senior", "sr", "junior", "jr", "lead", "principal", "staff", "head", "chief",
    "intern", "graduate", "entry level", "mid level", "associate",
)  # fmt: skip

# --- Cleaning (section 6 clean) -----------------------------------------------------------
TITLE_MATCH_MIN_SCORE = 60  # lenient rapidfuzz token_set_ratio; the LLM makes the final call

# --- Analysis fan-out (section 6 analyse_batch) -------------------------------------------
MAX_ANALYSE = 400  # freshest postings sent to the LLM; caps cost on very large markets
BATCH_SIZE = 40  # postings per LLM call; small enough for reliable structured output
MAX_SKILLS_PER_POSTING = 10
ANALYSE_MAX_CONCURRENCY = 4  # parallel batches; the shared LLM rate limiter also applies

# --- Aggregation (section 6 aggregate) ----------------------------------------------------
SKILL_FUZZY_MIN_SCORE = 92  # only near-identical spellings merge
SKILL_FUZZY_MIN_LENGTH = 5  # shorter names (C, C#, C++, R, Go) use the exact alias table only
TOP_SKILLS = 10
TOP_EMPLOYERS = 10
TOP_TITLES = 5
EVIDENCE_IDS_PER_INSIGHT = 5  # example posting ids shown under each insight (section 25 #4)
RECENT_DAYS_SHORT = 7  # "% posted in the last 7 days"
RECENT_DAYS_LONG = 30  # "% posted in the last 30 days"
MIN_RATE_SPAN_DAYS = 1  # postings per week is never computed over less than one day
# When the postings cover less than this share of the searched date range (for example the
# newest 200 Texas postings span 3 of 30 days), the brief says so next to the weekly rate.
SHORT_WINDOW_SHARE = 0.5
INSIGHT_SKILLS = 3  # the top skills that each get their own insight
LEAD_SKILLS = 3  # skills recommended to lead the job ad with

# --- Salary (section 8) -------------------------------------------------------------------
SALARY_MIN_POSTINGS = 5  # below this the brief says "insufficient salary data"
HOURS_PER_YEAR = 2080  # 40 hours x 52 weeks
WORKING_DAYS_PER_YEAR = 260  # 5 days x 52 weeks
MONTHS_PER_YEAR = 12
SALARY_IQR_MULTIPLIER = 1.5  # standard Tukey fence for outliers


class SalaryScale(NamedTuple):
    """Per-currency limits for reading a bare salary number (section 8, steps 4 and 7)."""

    hourly_max: float  # a value below this is read as hourly pay
    monthly_max: float  # below this (and not hourly) it is read as monthly pay
    annual_min: float  # plausible yearly range; values outside it are left out
    annual_max: float


# VERIFY: rough limits for each currency; tune them as real postings come in.
SALARY_SCALES: dict[str, SalaryScale] = {
    "USD": SalaryScale(200, 20_000, 15_000, 1_000_000),
    "GBP": SalaryScale(150, 15_000, 12_000, 750_000),
    "EUR": SalaryScale(150, 15_000, 12_000, 750_000),
    "CHF": SalaryScale(200, 25_000, 30_000, 1_000_000),
    "AUD": SalaryScale(250, 25_000, 25_000, 1_000_000),
    "CAD": SalaryScale(250, 25_000, 20_000, 1_000_000),
    "NZD": SalaryScale(250, 25_000, 25_000, 1_000_000),
    "SGD": SalaryScale(250, 25_000, 20_000, 1_000_000),
    "INR": SalaryScale(2_000, 150_000, 100_000, 50_000_000),
    "BRL": SalaryScale(500, 50_000, 15_000, 3_000_000),
    "MXN": SalaryScale(1_500, 150_000, 60_000, 10_000_000),
    "ZAR": SalaryScale(1_500, 150_000, 60_000, 10_000_000),
    "PLN": SalaryScale(500, 50_000, 30_000, 3_000_000),
}

# Static exchange rates, used only when the user asks for another currency; the brief says so.
# VERIFY: approximate rates, units of each currency per US dollar.
FX_UNITS_PER_USD: dict[str, float] = {
    "USD": 1.0, "EUR": 0.87, "GBP": 0.75, "CHF": 0.80, "AUD": 1.52, "CAD": 1.38,
    "NZD": 1.70, "SGD": 1.30, "INR": 88.0, "BRL": 5.40, "MXN": 18.5, "ZAR": 18.0, "PLN": 3.70,
}  # fmt: skip

# --- Confidence (section 9) ---------------------------------------------------------------
DEMAND_HIGH_MIN_RELEVANT = 50
DEMAND_MEDIUM_MIN_RELEVANT = 15
SALARY_HIGH_MIN_N = 30
SALARY_MEDIUM_MIN_N = 10
SALARY_HIGH_MAX_SPREAD = 0.6  # (P75 - P25) / median; wider than this is never High
SKILL_HIGH_MIN_SHARE = 0.25
SKILL_HIGH_MIN_RELEVANT = 50
SKILL_MEDIUM_MIN_SHARE = 0.15
SKILL_MEDIUM_MIN_RELEVANT = 15
EMPLOYERS_HIGH_MIN_RELEVANT = 50
EMPLOYERS_MEDIUM_MIN_RELEVANT = 15
COVERAGE_CAP = 0.8  # if less than 80% of postings were analysed, no insight is above Medium

# --- Hiring outlook (section 10) ----------------------------------------------------------
# Each signal scores 0, 1 or 2 against two cut-offs (at or above the first: 1, the second: 2).
OUTLOOK_VOLUME_PER_WEEK = (10, 30)  # relevant postings per week
OUTLOOK_EMPLOYERS = (10, 30)  # distinct employers hiring
OUTLOOK_SENIOR_SHARE = (0.25, 0.5)  # share of relevant postings at senior or lead level
OUTLOOK_PAY_SPREAD = (0.3, 0.6)  # (P75 - P25) / median
# Specialisation is scored the other way round: when even the most requested skill appears
# in few postings, requirements are scattered and niche. Below 0.5 scores 1, below 0.3 scores 2.
OUTLOOK_TOP_SKILL_SHARE = (0.5, 0.3)
OUTLOOK_HIGH_PRESSURE = 3  # volume score + pay-spread score at or above this is high pressure

# --- LLMs (sections 1 P8, 2, 21) ----------------------------------------------------------
PRIMARY_MODEL = "gemini-3.5-flash-lite"  # VERIFY: a current Flash or Flash-Lite with free quota
FALLBACK_MODEL = "llama-3.3-70b-versatile"  # VERIFY: a current Groq 70B-class model
# Each provider's recommended temperature (P8). None leaves Gemini at Google's own default:
# Gemini 3.5 models use fixed sampling and ignore (and warn about) any temperature we send.
# P8 sets Groq/Llama to 0. Reproducible numbers come from Python, not from temperature.
PRIMARY_TEMPERATURE: float | None = None
FALLBACK_TEMPERATURE = 0.0
PRIMARY_THINKING_LEVEL = "minimal"  # lowest thinking level, for speed and cost
# One limiter is shared by both models (section 22), so it runs at the primary's lower limit.
# The fallback's own free limit (about 20 RPM) is higher, so neither limit is ever exceeded.
LLM_REQUESTS_PER_MINUTE = 5  # VERIFY
# How often a request waiting for the token bucket checks again (LLM and Adzuna limiters).
RATE_LIMITER_CHECK_EVERY_S = 0.1
LLM_TIMEOUT_S = 60
LLM_MAX_RETRIES = 2  # SDK-level retries for network errors
LLM_STRUCTURED_ATTEMPTS = 2  # malformed structured output is retried once before the fallback

# --- Adzuna (section 6 Adzuna client) -----------------------------------------------------
ADZUNA_BASE_URL = "https://api.adzuna.com/v1/api/jobs"
ADZUNA_PAGE_SIZE = 50  # Adzuna's maximum results per page
ADZUNA_TIMEOUT_S = 10
ADZUNA_MAX_RETRIES = 3  # for 429, 5xx and timeouts; 400 and 401 are never retried
ADZUNA_BACKOFF_INITIAL_S = 1.0
ADZUNA_BACKOFF_MAX_S = 20.0
ADZUNA_RETRY_AFTER_MAX_S = 30.0  # never wait longer than this, even if Adzuna asks to
ADZUNA_MAX_CONCURRENCY = 2  # VERIFY
ADZUNA_REQUESTS_PER_MINUTE = 20  # VERIFY: Adzuna documents 25 per minute for free keys
ADZUNA_CACHE_DIR = PROJECT_ROOT / ".cache" / "adzuna"
ADZUNA_CACHE_TTL_S = 24 * 60 * 60  # job ads change daily, so a day-old answer is still useful

# Countries Adzuna serves, with the currency used for salaries there (section 19).
SUPPORTED_COUNTRIES: dict[str, tuple[str, str]] = {
    "at": ("Austria", "EUR"),
    "au": ("Australia", "AUD"),
    "be": ("Belgium", "EUR"),
    "br": ("Brazil", "BRL"),
    "ca": ("Canada", "CAD"),
    "ch": ("Switzerland", "CHF"),
    "de": ("Germany", "EUR"),
    "es": ("Spain", "EUR"),
    "fr": ("France", "EUR"),
    "gb": ("United Kingdom", "GBP"),
    "in": ("India", "INR"),
    "it": ("Italy", "EUR"),
    "mx": ("Mexico", "MXN"),
    "nl": ("Netherlands", "EUR"),
    "nz": ("New Zealand", "NZD"),
    "pl": ("Poland", "PLN"),
    "sg": ("Singapore", "SGD"),
    "us": ("United States", "USD"),
    "za": ("South Africa", "ZAR"),
}
