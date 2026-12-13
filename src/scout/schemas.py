"""Pydantic v2 models for every structured value in the graph (sections 5-7).

The LLM fills ParsedRequest, SearchPlan, PostingExtraction and the brief's prose.
Python fills everything else, including every number in MarketStats.
"""

from datetime import datetime
from typing import Literal, TypedDict

from pydantic import BaseModel, Field, field_validator

from scout import config

Confidence = Literal["High", "Medium", "Low"]
OutlookLabel = Literal["Favourable", "Competitive", "Hard to fill"]
LocationScope = Literal["city", "region", "country", "remote"]
Seniority = Literal["intern", "junior", "mid", "senior", "lead", "unknown"]
PayPeriod = Literal["annual", "monthly", "daily", "hourly", "unknown"]


# --- Understanding the request -------------------------------------------------------------


class QA(BaseModel):
    """One clarifying question and the user's answer."""

    question: str
    answer: str


class UserPrefs(BaseModel):
    """Preferences remembered per user in the Store between runs (stretch goal)."""

    currency: str | None = None
    country_code: str | None = None


class ParsedRequest(BaseModel):
    """The user's request in typed form. Written only by intake."""

    role: str = Field(description="The role as the user wrote it, e.g. 'Data Analyst'.")
    normalised_title: str = Field(description="The standard job title to search for.")
    location_raw: str = Field(description="The location exactly as the user typed it.")
    where: str = Field(
        description="City or region sent to Adzuna. Empty for country-wide or remote searches."
    )
    where_aliases: list[str] = Field(
        default_factory=list, description="Other spellings, e.g. 'Bengaluru' for 'Bangalore'."
    )
    location_scope: LocationScope
    country_code: str = Field(description="Two-letter Adzuna country code, e.g. 'in' or 'us'.")
    country_supported: bool = Field(description="True if Adzuna serves this country.")
    seniority: Seniority | None = Field(default=None, description="None means all seniorities.")
    remote: bool | None = Field(
        default=None, description="True for remote only, False for on-site only, None for either."
    )
    currency: str = Field(description="Three-letter currency code for salaries, e.g. 'INR'.")
    is_clear: bool = Field(description="True when nothing important is missing or ambiguous.")


class Ambiguity(BaseModel):
    """Something intake could not safely assume, with the question that resolves it."""

    topic: str = Field(description="What is unclear, e.g. 'role' or 'location'.")
    question: str


class IntakeResult(BaseModel):
    """Structured output of the intake LLM call."""

    request: ParsedRequest
    ambiguities: list[Ambiguity] = Field(
        default_factory=list, description="Most important first. Empty when the request is clear."
    )


# --- Searching -----------------------------------------------------------------------------


class SearchPlan(BaseModel):
    """How to search Adzuna. Written by plan, approve_plan (edits) and broaden."""

    title_variants: list[str] = Field(
        min_length=config.MIN_TITLE_VARIANTS, max_length=config.MAX_TITLE_VARIANTS
    )
    exclude_terms: list[str] = Field(default_factory=list)
    where: str = Field(description="City or region; empty for country-wide or remote.")
    distance_km: int | None = Field(
        default=config.CITY_DISTANCE_KM,
        ge=0,
        description="Radius around a city. None for a region, country or remote search.",
    )
    max_days_old: int = Field(default=config.DEFAULT_MAX_DAYS_OLD, ge=1)
    target_count: int = Field(default=config.TARGET_COUNT, ge=1)
    broader_titles: list[str] = Field(default_factory=list, description="Used on broaden retry 1.")
    broader_where: str = Field(default="", description="State or country used on retry 2.")


class Posting(BaseModel):
    """A slim job posting: only the fields the analysis needs."""

    id: str
    title: str
    company: str | None = None
    location: str | None = None
    created: datetime
    salary_min: float | None = None
    salary_max: float | None = None
    salary_is_predicted: bool = False
    contract_time: str | None = None
    snippet: str = ""
    url: str
    source_query: str = Field(description="The title variant whose search returned this posting.")


class SearchCount(BaseModel):
    """How many postings one search downloaded, and how many Adzuna has in all."""

    title: str
    max_days_old: int
    fetched: int
    total: int = Field(
        description="Adzuna's count of every ad matching the search in its date range; at "
        "least fetched. Larger when the search stopped at the newest max_results postings."
    )


# --- Analysis ------------------------------------------------------------------------------


class PostingExtraction(BaseModel):
    """What the LLM read from one posting."""

    posting_id: str
    relevant: bool = Field(description="True if this posting is really the requested role.")
    seniority: Seniority
    skills: list[str] = Field(
        default_factory=list,
        description=f"Canonical skill names, at most {config.MAX_SKILLS_PER_POSTING}.",
    )
    pay_period_hint: PayPeriod = "unknown"

    @field_validator("skills")
    @classmethod
    def keep_top_skills(cls, skills: list[str]) -> list[str]:
        """Trim extra skills instead of rejecting the whole batch."""
        return skills[: config.MAX_SKILLS_PER_POSTING]


class BatchExtraction(BaseModel):
    """Structured output of one analyse_batch LLM call."""

    extractions: list[PostingExtraction]


class BatchInput(TypedDict):
    """The Send payload for analyse_batch: one batch, not the full AgentState.

    request travels with the batch because a node reached by Send sees only its payload,
    and relevance is judged against the requested role.
    """

    batch_id: int
    postings: list[Posting]
    request: ParsedRequest


class NameCount(BaseModel):
    """A name with how many relevant postings it appears in (employers, titles)."""

    name: str
    count: int


class SkillShare(BaseModel):
    """A skill, how many relevant postings mention it, and that count as a share."""

    name: str
    count: int
    share: float


class DemandStats(BaseModel):
    """How much hiring there is and how fresh it is."""

    relevant: int
    share_last_7_days: float
    share_last_30_days: float
    median_age_days: float | None
    matching_total: int = Field(
        description="Ads Adzuna counts for all searches together, an ad found by two searches "
        "counted twice. More than MarketStats.postings_fetched when searches were capped."
    )
    window_days: int = Field(description="The date range searched, in days.")
    estimated_relevant: float = Field(
        description="Relevant ads in the whole date range: matching_total scaled by the "
        "downloaded sample's share of unique, relevant postings."
    )
    postings_per_week: float = Field(description="estimated_relevant spread over window_days.")
    distinct_employers: int
    top_employers: list[NameCount]


class SalaryStats(BaseModel):
    """Pay among relevant postings, in one currency and per year (section 8)."""

    currency: str
    period: Literal["annual"] = "annual"
    n_with_salary: int
    disclosure_share: float
    median: float | None
    p25: float | None
    p75: float | None
    sufficient: bool = Field(description="False means 'insufficient salary data'.")


class MarketStats(BaseModel):
    """Every number and label in the brief. Written only by aggregate."""

    run_started_at: datetime = Field(description="Recency is measured from this UTC time.")
    postings_fetched: int
    candidates: int
    sent_for_analysis: int
    analysed: int
    relevant: int
    coverage: float = Field(description="Analysed postings / postings sent for analysis.")
    demand: DemandStats
    salary: SalaryStats
    skills: list[SkillShare]
    top_titles: list[NameCount]
    salary_excluded: dict[str, int] = Field(description="Reason -> salaries left out.")
    confidence: dict[str, Confidence] = Field(description="metric_key -> confidence.")
    evidence_ids: dict[str, list[str]] = Field(description="metric_key -> example posting ids.")
    outlook_label: OutlookLabel
    outlook_signals: dict[str, int] = Field(description="Signal name -> score from 0 to 2.")


# --- What the LLM writes for the brief -----------------------------------------------------


class InsightSentence(BaseModel):
    """The LLM's wording for one insight draft."""

    metric_key: str
    text: str = Field(description="One sentence. Copy numbers exactly as given.")


class BriefProse(BaseModel):
    """Structured output of the write_brief LLM call: words only, no new numbers."""

    summary: str = Field(description="2-3 sentences for a hiring manager.")
    insight_sentences: list[InsightSentence]
    outlook_reason: str = Field(description="One line explaining the given outlook label.")
    lead_skills: list[str] = Field(description="Chosen only from the lead skill choices given.")
    job_title: str = Field(description="Chosen only from the top titles given.")


# --- The brief (section 7) -----------------------------------------------------------------


class Insight(BaseModel):
    """One finding, with how sure we are and how many postings back it."""

    text: str
    confidence: Confidence
    n_postings: int
    metric_key: str
    evidence_ids: list[str] = Field(
        default_factory=list, description="Up to 5 example posting ids, filled by Python."
    )


class SalaryBand(BaseModel):
    """Recommended pay range."""

    low: float | None
    high: float | None
    currency: str
    period: Literal["annual"] = "annual"


class Recommendations(BaseModel):
    """What to hire for: title, pay and the skills to lead with."""

    job_title: str
    salary_band: SalaryBand
    lead_skills: list[str]
    lead_skills_confidence: Confidence = Field(
        default="Low",
        description="The weakest confidence among lead_skills. Low means too few postings "
        "mention them to call them requirements: a starting point only.",
    )


class HiringOutlook(BaseModel):
    """Exactly one label, chosen by Python, and a one-line reason."""

    label: OutlookLabel
    reason: str


class RunNotes(BaseModel):
    """What the run did, so a reader can judge the evidence."""

    questions_and_answers: list[QA]
    postings_fetched: int
    candidates: int
    relevant: int
    analysed: int
    dropped: dict[str, int]
    retries_used: int
    assumptions: list[str]
    errors: list[str]


class MarketBrief(BaseModel):
    """The final hiring brief, rendered to brief.json and brief.md."""

    role: str
    location: str
    generated_at: datetime
    summary: str
    insights: list[Insight]
    recommendations: Recommendations
    outlook: HiringOutlook
    run_notes: RunNotes
