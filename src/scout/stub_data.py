"""Fake but realistic data so the skeleton graph runs end to end with no keys (build step 3).

Only stub nodes use this module, and it is deleted when the real nodes replace them in build
steps 4-7. Company names are fictional. Tests change POSTINGS_PER_SEARCH to simulate thin
or empty markets.
"""

import statistics
from collections import Counter
from datetime import UTC, datetime, timedelta

from scout import config
from scout.schemas import (
    QA,
    Ambiguity,
    DemandStats,
    MarketStats,
    NameCount,
    ParsedRequest,
    Posting,
    PostingExtraction,
    SalaryStats,
    SkillShare,
)

POSTINGS_PER_SEARCH = 45  # per title variant per round
SHARED_IDS_PER_SEARCH = 10  # every title's first postings share ids, so clean has duplicates
NO_SALARY_EVERY = 4  # every 4th posting hides its salary
NOT_RELEVANT_EVERY = 10  # every 10th posting is judged not relevant
DAYS_SPREAD = 30  # postings are spread over the last 30 days
SKILLS_PER_POSTING = 4

COMPANIES = ["Northwind Analytics", "Contoso", "Fabrikam", "Globex", "Initech", "Umbrella Labs"]
SKILLS = ["SQL", "Python", "Excel", "Power BI", "Tableau", "Statistics", "AWS", "Git"]
SENIORITY_CYCLE = ["junior", "mid", "mid", "senior", "lead"]
SALARY_RANGES = {"in": (600_000, 1_800_000), "us": (70_000, 160_000)}
DEFAULT_SALARY_RANGE = (40_000, 90_000)
SALARY_STEP = 0.07  # fraction of the range between neighbouring postings
SALARY_MAX_RATIO = 1.2  # salary_max is 20% above salary_min

GENERIC_ROLES = {"engineer", "developer", "analyst", "manager", "designer"}
# place -> (where, scope, country, aliases). "ng" is deliberately unsupported by Adzuna.
KNOWN_PLACES: dict[str, tuple[str, str, str, list[str]]] = {
    "bangalore": ("Bangalore", "city", "in", ["Bengaluru"]),
    "bengaluru": ("Bangalore", "city", "in", ["Bengaluru"]),
    "austin": ("Austin", "city", "us", []),
    "dallas": ("Dallas", "city", "us", []),
    "houston": ("Houston", "city", "us", []),
    "texas": ("Texas", "region", "us", []),
    "london": ("London", "city", "gb", []),
    "india": ("", "country", "in", []),
    "lagos": ("Lagos", "city", "ng", []),
}
REGION_OR_CITY = {"texas", "washington"}

ROLE_QUESTION = "Which kind of {role} do you mean, for example software, data or civil?"
REGION_QUESTION = "Do you mean the whole of {place}, or a city such as Austin or Dallas?"
COUNTRY_QUESTION = "Adzuna has no data for that country. Which supported country should I use?"
PLACE_QUESTION = "I don't know '{place}'. Which city or country should I search?"


def parse_request(
    raw_request: str, clarifications: list[QA]
) -> tuple[ParsedRequest, list[Ambiguity]]:
    """Read "Role, Location" plus any answers, and list what is still ambiguous."""
    role, _, place = (part.strip() for part in raw_request.partition(","))
    answers = {qa.question: qa.answer.strip() for qa in clarifications if qa.answer.strip()}
    ambiguities = []

    role_question = ROLE_QUESTION.format(role=role.lower())
    if role.lower() in GENERIC_ROLES:
        answer = answers.get(role_question)
        if answer is None:
            ambiguities.append(Ambiguity(topic="role", question=role_question))
        elif role.lower() in answer.lower():
            role = answer.title()
        else:
            role = f"{answer.title()} {role}"

    place, place_ambiguity = _resolve_place(place, answers)
    if place_ambiguity:
        ambiguities.append(place_ambiguity)
    return _parsed(role, place, is_clear=not ambiguities), ambiguities


def _resolve_place(place: str, answers: dict[str, str]) -> tuple[str, Ambiguity | None]:
    """Apply a location answer if there is one; otherwise say what is unclear."""
    for question in _place_questions(place):
        answer = answers.get(question)
        if answer is not None:
            return (answer if answer.lower() in KNOWN_PLACES else place), None
    key = place.lower()
    if key in REGION_OR_CITY:
        question = REGION_QUESTION.format(place=place)
    elif key not in KNOWN_PLACES:
        question = PLACE_QUESTION.format(place=place)
    elif KNOWN_PLACES[key][2] not in config.SUPPORTED_COUNTRIES:
        question = COUNTRY_QUESTION
    else:
        return place, None
    return place, Ambiguity(topic="location", question=question)


def _place_questions(place: str) -> list[str]:
    return [
        REGION_QUESTION.format(place=place),
        PLACE_QUESTION.format(place=place),
        COUNTRY_QUESTION,
    ]


def _parsed(role: str, place: str, is_clear: bool) -> ParsedRequest:
    where, scope, country, aliases = KNOWN_PLACES.get(place.lower(), (place, "city", "us", []))
    currency = config.SUPPORTED_COUNTRIES.get(country, ("", "USD"))[1]
    return ParsedRequest(
        role=role,
        normalised_title=role.title(),
        location_raw=place,
        where=where,
        where_aliases=aliases,
        location_scope=scope,
        country_code=country,
        country_supported=country in config.SUPPORTED_COUNTRIES,
        currency=currency,
        is_clear=is_clear,
    )


def fake_postings(title: str, where: str, country: str, max_results: int) -> list[Posting]:
    """Postings for one search, newest first, with a few salaries hidden."""
    now = datetime.now(UTC)
    low, high = SALARY_RANGES.get(country, DEFAULT_SALARY_RANGE)
    postings = []
    for number in range(min(POSTINGS_PER_SEARCH, max_results)):
        shared = number < SHARED_IDS_PER_SEARCH
        posting_id = f"stub-{where}-{number}" if shared else f"stub-{title}-{where}-{number}"
        salary = low + (high - low) * ((number * SALARY_STEP) % 1)
        has_salary = number % NO_SALARY_EVERY != 0
        postings.append(
            Posting(
                id=posting_id.lower().replace(" ", "-"),
                title=title,
                company=COMPANIES[number % len(COMPANIES)],
                location=where or country.upper(),
                created=now - timedelta(days=number % DAYS_SPREAD),
                salary_min=salary if has_salary else None,
                salary_max=salary * SALARY_MAX_RATIO if has_salary else None,
                snippet=f"{title} role working with {', '.join(_skills_for(number))}.",
                url=f"https://example.com/stub-jobs/{posting_id}",
                source_query=title,
            )
        )
    return postings


def fake_extraction(posting: Posting, position: int) -> PostingExtraction:
    """What the LLM might read from one posting."""
    return PostingExtraction(
        posting_id=posting.id,
        relevant=position % NOT_RELEVANT_EVERY != NOT_RELEVANT_EVERY - 1,
        seniority=SENIORITY_CYCLE[position % len(SENIORITY_CYCLE)],
        skills=_skills_for(position),
        pay_period_hint="annual",
    )


def _skills_for(number: int) -> list[str]:
    return [SKILLS[(number + offset) % len(SKILLS)] for offset in range(SKILLS_PER_POSTING)]


def fake_market_stats(
    candidates: list[Posting],
    extractions: list[PostingExtraction],
    postings_fetched: int,
    currency: str,
) -> MarketStats:
    """Simple counts standing in for the real aggregate (sections 8-10)."""
    relevant_ids = {row.posting_id for row in extractions if row.relevant}
    relevant = [posting for posting in candidates if posting.id in relevant_ids]
    skill_counts = Counter(skill for row in extractions if row.relevant for skill in row.skills)
    employers = Counter(posting.company or "Unknown" for posting in relevant)
    salaries = [posting.salary_min for posting in relevant if posting.salary_min is not None]
    sent = min(len(candidates), config.MAX_ANALYSE)
    return MarketStats(
        run_started_at=datetime.now(UTC),
        postings_fetched=postings_fetched,
        candidates=len(candidates),
        sent_for_analysis=sent,
        analysed=len(extractions),
        relevant=len(relevant),
        coverage=len(extractions) / sent if sent else 0.0,
        demand=_fake_demand(relevant, employers),
        salary=_fake_salary(salaries, len(relevant), currency),
        skills=[
            SkillShare(name=name, count=count, share=count / len(relevant))
            for name, count in skill_counts.most_common(config.TOP_SKILLS)
        ],
        top_titles=[NameCount(name=name, count=count) for name, count in _top_titles(relevant)],
        salary_excluded={},
        confidence={"demand": "Medium", "salary": "Medium", "skills": "Medium"},
        evidence_ids={"demand": [p.id for p in relevant[: config.EVIDENCE_IDS_PER_INSIGHT]]},
        outlook_label="Competitive" if relevant else "Favourable",
        outlook_signals={},
    )


def _fake_demand(relevant: list[Posting], employers: Counter[str]) -> DemandStats:
    # Recency shares and age are fixed placeholders until stats.py exists.
    return DemandStats(
        relevant=len(relevant),
        share_last_7_days=0.25 if relevant else 0.0,
        share_last_30_days=1.0 if relevant else 0.0,
        median_age_days=15.0 if relevant else None,
        postings_per_week=len(relevant) / 4,
        distinct_employers=len(employers),
        top_employers=[
            NameCount(name=name, count=count)
            for name, count in employers.most_common(config.TOP_EMPLOYERS)
        ],
    )


def _fake_salary(salaries: list[float], relevant: int, currency: str) -> SalaryStats:
    sufficient = len(salaries) >= config.SALARY_MIN_POSTINGS
    quartiles = statistics.quantiles(salaries, n=4) if sufficient else [None, None, None]
    return SalaryStats(
        currency=currency,
        n_with_salary=len(salaries),
        disclosure_share=len(salaries) / relevant if relevant else 0.0,
        median=quartiles[1],
        p25=quartiles[0],
        p75=quartiles[2],
        sufficient=sufficient,
    )


def _top_titles(relevant: list[Posting]) -> list[tuple[str, int]]:
    return Counter(posting.title for posting in relevant).most_common(config.TOP_TITLES)
