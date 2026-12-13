"""write_brief: write the brief's words around the numbers from aggregate.

Reads stats, request, plan, clarifications, dropped, retry_count, errors.
Writes brief, run_notes and, if the models fail, errors.

Python first writes the whole brief as a plain template, every number already in it. The
model then rewrites the wording and picks lead skills and a job title. A model sentence is
kept only if every number in it also appears in Python's version; skills and titles must
come from the stats. Confidence, counts, evidence, the salary band and the outlook label
always come from MarketStats. If both models fail, the template ships as it is.

Only skills with at least Medium confidence are recommended to lead the job ad with. If no
top skill reaches Medium, the most mentioned ones are named as a starting point instead, and
a summary that still tells the reader to lead with them is replaced by the template's.
"""

import logging
import re
from datetime import UTC, datetime

from scout import llm, prompts
from scout.config import (
    FX_UNITS_PER_USD,
    INSIGHT_SKILLS,
    LEAD_SKILLS,
    MIN_CANDIDATES,
    RECENT_DAYS_SHORT,
    SALARY_MIN_POSTINGS,
    SKILL_MEDIUM_MIN_RELEVANT,
    SKILL_MEDIUM_MIN_SHARE,
    SUPPORTED_COUNTRIES,
)
from scout.render import count, money, percent, rate
from scout.schemas import (
    BriefProse,
    Confidence,
    HiringOutlook,
    Insight,
    InsightSentence,
    MarketBrief,
    MarketStats,
    ParsedRequest,
    Recommendations,
    RunNotes,
    SalaryBand,
    SearchPlan,
)
from scout.state import AgentState
from scout.stats import DEMAND, EMPLOYERS, SALARY, skill_key, volume_is_estimated

logger = logging.getLogger(__name__)

NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
# Advice to lead the job ad with a skill ("lead with", "lead the job ad"), not a "Lead" title.
LEAD_ADVICE = re.compile(r"\blead\s+(?:with|the|your|its|job)\b", re.IGNORECASE)


async def write_brief(state: AgentState) -> dict:
    """Template first, model wording second, numbers always from MarketStats."""
    market, request, search_plan = state["stats"], state["request"], state["plan"]
    assert market and request and search_plan, "write_brief runs after aggregate"
    area = search_area(search_plan, request)
    template = template_prose(market, request, search_plan, area)
    errors: list[str] = []
    prose = None
    if market.relevant:  # with no data there is nothing for the model to word
        prose, errors = await ask_model(brief_data(market, request, area, template, state))
    final, replaced = settle_prose(prose, template, market)

    brief = MarketBrief(
        role=request.normalised_title,
        location=area,
        generated_at=datetime.now(UTC),
        summary=final.summary,
        insights=insights(final, market),
        recommendations=Recommendations(
            job_title=final.job_title,
            salary_band=SalaryBand(
                low=market.salary.p25, high=market.salary.p75, currency=market.salary.currency
            ),
            lead_skills=final.lead_skills,
            lead_skills_confidence=weakest_level(market, final.lead_skills),
        ),
        outlook=HiringOutlook(label=market.outlook_label, reason=final.outlook_reason),
        run_notes=run_notes(state, market, request, area, errors),
    )
    return {"brief": brief, "run_notes": [describe(prose, replaced, market)], "errors": errors}


# --- The template ---------------------------------------------------------------------------


def template_prose(
    market: MarketStats, request: ParsedRequest, search_plan: SearchPlan, area: str
) -> BriefProse:
    """The whole brief in plain Python wording; used as is if the models fail."""
    choices, backed = lead_choices(market)
    skills = choices[:LEAD_SKILLS]
    return BriefProse(
        summary=template_summary(market, request, search_plan, area, skills, backed),
        insight_sentences=insight_drafts(market),
        outlook_reason=template_reason(market),
        lead_skills=skills,
        job_title=template_title(market, request),
    )


def insight_drafts(market: MarketStats) -> list[InsightSentence]:
    """One sentence per insight, with every number written exactly as the brief shows it."""
    if not market.relevant:
        return [draft(DEMAND, no_data_sentence(market))]
    salary = market.salary
    drafts = [demand_draft(market), employers_draft(market)]
    if salary.sufficient:
        text = (
            f"The median stated salary is {money(salary.median, salary.currency)} a year; the "
            f"middle half pay {money(salary.p25, salary.currency)} to "
            f"{money(salary.p75, salary.currency)}, from {count(salary.n_with_salary)} postings "
            f"that state pay ({percent(salary.disclosure_share)} of relevant postings)."
        )
    else:
        text = (
            f"Only {count(salary.n_with_salary)} postings state pay, too few for a salary "
            f"figure (at least {SALARY_MIN_POSTINGS} are needed)."
        )
    drafts.append(draft(SALARY, text))
    for skill in market.skills[:INSIGHT_SKILLS]:
        text = (
            f"{skill.name} is asked for in {percent(skill.share)} of relevant postings "
            f"({count(skill.count)})."
        )
        drafts.append(draft(skill_key(skill.name), text))
    return drafts


def no_data_sentence(market: MarketStats) -> str:
    """Why there are no figures: nothing relevant was found, or nothing could be analysed."""
    if not market.analysed and market.candidates:
        return (
            f"{count(market.candidates)} postings were found but none could be analysed, so "
            "there are no market figures."
        )
    return "No relevant postings were found, so there are no market figures."


def demand_draft(market: MarketStats) -> InsightSentence:
    """How much hiring: counted when every match was downloaded, otherwise estimated."""
    demand = market.demand
    weekly, window = rate(demand.postings_per_week), demand.window_days
    if volume_is_estimated(market):
        # No 7-day share here: the downloads are the newest ads, so they are recent by design.
        text = (
            f"Adzuna lists {count(demand.matching_total)} matching ads from the last {window} "
            f"days, an estimated {estimate(market)} of them relevant (about {weekly} a week); "
            f"the other figures come from the newest {count(demand.relevant)}."
        )
    else:
        text = (
            f"{count(demand.relevant)} relevant postings over the last {window} days, about "
            f"{weekly} a week; {percent(demand.share_last_7_days)} were posted in the last "
            f"{RECENT_DAYS_SHORT} days."
        )
    return draft(DEMAND, text)


def estimate(market: MarketStats) -> str:
    """The estimated number of relevant ads in the whole date range, as the brief writes it."""
    return count(round(market.demand.estimated_relevant))


def employers_draft(market: MarketStats) -> InsightSentence:
    """How many employers are hiring and who is most active."""
    demand = market.demand
    if not demand.top_employers:
        return draft(EMPLOYERS, "The relevant postings do not name their employers.")
    top = demand.top_employers[0]
    if top.count == 1:
        employers = count(demand.distinct_employers)
        return draft(EMPLOYERS, f"{employers} employers are hiring, each with a single posting.")
    return draft(
        EMPLOYERS,
        f"{count(demand.distinct_employers)} employers are hiring; {top.name} has the most "
        f"postings ({count(top.count)}).",
    )


def draft(metric_key: str, text: str) -> InsightSentence:
    """One Python-written insight sentence, tagged with the metric it describes."""
    return InsightSentence(metric_key=metric_key, text=text)


def template_summary(
    market: MarketStats,
    request: ParsedRequest,
    search_plan: SearchPlan,
    area: str,
    skills: list[str],
    backed: bool,
) -> str:
    """Two or three sentences: how much hiring, what it pays, what to do."""
    role, searched = request.normalised_title, search_plan.max_days_old
    if not market.analysed and market.candidates:
        return (
            f"{count(market.candidates)} {role} postings were found in {area}, but none could "
            "be analysed because the language models were unavailable, so this brief has no "
            "market figures. Please try again later."
        )
    if not market.relevant:
        broader = ", ".join(search_plan.broader_titles) or "a broader job title"
        return (
            f"No relevant {role} postings were found in {area} over the last {searched} days, so "
            f"this brief has no market figures. Try {broader}, or a wider area."
        )
    salary = market.salary
    if salary.sufficient:
        pay = (
            f"The middle half of stated salaries is {money(salary.p25, salary.currency)} to "
            f"{money(salary.p75, salary.currency)} a year."
        )
    else:
        pay = "Too few postings state pay to recommend a salary band."
    lead = lead_sentence(market, skills, backed)
    weekly, window = rate(market.demand.postings_per_week), market.demand.window_days
    if volume_is_estimated(market):
        volume = (
            f"An estimated {estimate(market)} relevant {role} postings appeared in {area} over "
            f"the last {window} days, about {weekly} a week; the figures below come from the "
            f"newest {count(market.relevant)}."
        )
    else:
        volume = (
            f"{count(market.relevant)} relevant {role} postings were found in {area} over the "
            f"last {window} days, about {weekly} a week."
        )
    return f"{volume} {pay}{lead}"


def lead_sentence(market: MarketStats, skills: list[str], backed: bool) -> str:
    """What to lead the job ad with, or why the most mentioned skills are only a start."""
    if not skills:
        return ""
    named = ", ".join(skills)
    if backed:
        return f" Lead the job ad with {named}."
    if market.relevant < SKILL_MEDIUM_MIN_RELEVANT:
        plural = "" if market.relevant == 1 else "s"
        why = f"With only {count(market.relevant)} relevant posting{plural},"
    else:
        share = percent(SKILL_MEDIUM_MIN_SHARE)
        why = f"No skill appears in {share} or more of the postings, so"
    return (
        f" {why} treat the most mentioned skills ({named}) as a starting point, not a requirement."
    )


def lead_choices(market: MarketStats) -> tuple[list[str], bool]:
    """The skills a job ad may lead with, and whether postings back them (Medium or better).

    When no top skill reaches Medium, every top skill is a choice, but only as a starting point.
    """
    backed = [skill.name for skill in market.skills if skill_level(market, skill.name) != "Low"]
    if backed:
        return backed, True
    return [skill.name for skill in market.skills], False


def skill_level(market: MarketStats, name: str) -> Confidence:
    """A top skill's confidence, as its insight shows it."""
    return market.confidence.get(skill_key(name), "Low")


def weakest_level(market: MarketStats, skills: list[str]) -> Confidence:
    """The lowest confidence among the skills; Low when there are none."""
    levels = {skill_level(market, name) for name in skills}
    for level in ("Low", "Medium", "High"):
        if level in levels:
            return level
    return "Low"


def template_reason(market: MarketStats) -> str:
    """Why the outlook label fits, from the same signals that chose it."""
    if not market.candidates:
        return "No postings, so no evidence either way."
    if not market.analysed:
        return "No postings could be analysed, so no evidence either way."
    if not market.relevant:
        return "No relevant postings, so no evidence either way."
    signals, demand = market.outlook_signals, market.demand
    weekly, employers = rate(demand.postings_per_week), count(demand.distinct_employers)
    if market.outlook_label == "Hard to fill":
        reasons = []
        if signals["seniority"] == 2:
            reasons.append("most roles are senior or lead")
        if signals["specialisation"] == 2:
            reasons.append("even the most requested skill appears in few postings")
        return (
            f"About {weekly} postings a week with varying pay show strong demand, and "
            f"{' and '.join(reasons)}."
        )
    if market.outlook_label == "Competitive":
        return f"{employers} employers post about {weekly} roles a week, so candidates have choice."
    return (
        f"Demand is moderate (about {weekly} postings a week from {employers} employers), "
        "so a fair offer should attract candidates."
    )


def template_title(market: MarketStats, request: ParsedRequest) -> str:
    """The requested title if it is among the common ones, else the most common title."""
    titles = [title.name for title in market.top_titles]
    if request.normalised_title.lower() in (title.lower() for title in titles):
        return request.normalised_title
    return titles[0] if titles else request.normalised_title


# --- The model ------------------------------------------------------------------------------


async def ask_model(data: dict) -> tuple[BriefProse | None, list[str]]:
    """One structured call; None and an error note if both models fail."""
    try:
        model = llm.get_structured(BriefProse)
        return await model.ainvoke(prompts.brief_messages(data)), []
    except Exception as error:
        logger.warning("write_brief model call failed: %s", error)
        return None, [f"write_brief: the models were unavailable ({error}); used template prose"]


def brief_data(
    market: MarketStats, request: ParsedRequest, area: str, template: BriefProse, state: AgentState
) -> dict:
    """The small JSON the model sees: drafts, label, signals and the lists to choose from."""
    choices, backed = lead_choices(market)
    return {
        "role": request.normalised_title,
        "location": area,
        "seniority": request.seniority or "all levels",
        "answers": [qa.model_dump() for qa in state["clarifications"]],
        "summary_draft": template.summary,
        "insight_drafts": [sentence.model_dump() for sentence in template.insight_sentences],
        "outlook": {
            "label": market.outlook_label,
            "signals_0_to_2": market.outlook_signals,
            "reason_draft": template.outlook_reason,
        },
        "lead_skill_choices": choices,
        "skills_evidence": "solid" if backed else "thin",
        "top_titles": [title.name for title in market.top_titles],
    }


def settle_prose(
    prose: BriefProse | None, template: BriefProse, market: MarketStats
) -> tuple[BriefProse, int]:
    """Keep the model's wording only where it is safe; count the pieces replaced."""
    if prose is None:
        return template, 0
    rejected = 0
    written = {sentence.metric_key: sentence.text for sentence in prose.insight_sentences}
    sentences = []
    for sentence in template.insight_sentences:
        text = written.get(sentence.metric_key, "")
        if not uses_known_numbers(text, sentence.text):
            text, rejected = sentence.text, rejected + 1
        sentences.append(InsightSentence(metric_key=sentence.metric_key, text=text.strip()))

    template_text = " ".join(
        [template.summary, template.outlook_reason]
        + [sentence.text for sentence in template.insight_sentences]
    )
    summary, reason = prose.summary, prose.outlook_reason
    choices, backed = lead_choices(market)
    lead_skills = known_skills(prose.lead_skills, choices) or template.lead_skills
    if (
        not uses_known_numbers(summary, template_text)
        or not names_a_skill(summary, lead_skills)
        or (not backed and LEAD_ADVICE.search(summary))
    ):
        # The template summary names its own lead skills, so keep those with it.
        summary, lead_skills, rejected = template.summary, template.lead_skills, rejected + 1
    if not uses_known_numbers(reason, template_text):
        reason, rejected = template.outlook_reason, rejected + 1
    return BriefProse(
        summary=summary.strip(),
        insight_sentences=sentences,
        outlook_reason=reason.strip(),
        lead_skills=lead_skills,
        job_title=known_title(prose.job_title, market) or template.job_title,
    ), rejected


def uses_known_numbers(written: str, trusted: str) -> bool:
    """True if the text is not empty and every number in it appears in the trusted text."""
    return bool(written.strip()) and set(NUMBER.findall(written)) <= set(NUMBER.findall(trusted))


def names_a_skill(summary: str, lead_skills: list[str]) -> bool:
    """True if the summary tells the reader what to lead with (or there are no skills)."""
    return not lead_skills or any(skill.lower() in summary.lower() for skill in lead_skills)


def known_skills(chosen: list[str], choices: list[str]) -> list[str]:
    """The model's lead skills that are among the choices, in the stats' spelling."""
    allowed = {name.lower(): name for name in choices}
    picked = [allowed[name.strip().lower()] for name in chosen if name.strip().lower() in allowed]
    return list(dict.fromkeys(picked))[:LEAD_SKILLS]


def known_title(chosen: str, market: MarketStats) -> str | None:
    """The model's job title if it is one of the top titles."""
    titles = {title.name.lower(): title.name for title in market.top_titles}
    return titles.get(chosen.strip().lower())


# --- Assembling the brief -------------------------------------------------------------------


def insights(final: BriefProse, market: MarketStats) -> list[Insight]:
    """Each sentence with its confidence, sample size and evidence from MarketStats."""
    sample = {SALARY: market.salary.n_with_salary}
    return [
        Insight(
            text=sentence.text,
            confidence=market.confidence.get(sentence.metric_key, "Low"),
            n_postings=sample.get(sentence.metric_key, market.relevant),
            metric_key=sentence.metric_key,
            evidence_ids=market.evidence_ids.get(sentence.metric_key, []),
        )
        for sentence in final.insight_sentences
    ]


def run_notes(
    state: AgentState, market: MarketStats, request: ParsedRequest, area: str, errors: list[str]
) -> RunNotes:
    """Counts, questions, assumptions, everything left out and every error."""
    salary_left_out = {
        f"salary {reason}": number for reason, number in market.salary_excluded.items()
    }
    return RunNotes(
        questions_and_answers=state["clarifications"],
        postings_fetched=market.postings_fetched,
        candidates=market.candidates,
        relevant=market.relevant,
        analysed=market.analysed,
        dropped={**state["dropped"], **salary_left_out},
        retries_used=state["retry_count"],
        assumptions=assumptions(state, market, request, area),
        errors=[*state["errors"], *errors],
    )


def assumptions(
    state: AgentState, market: MarketStats, request: ParsedRequest, area: str
) -> list[str]:
    """Every default and limit a reader should know about, worked out from the run."""
    search_plan = state["plan"]
    assert search_plan is not None
    notes = [
        f"Search area: {area}; searched postings from the last {search_plan.max_days_old} days.",
        *sample_note(market),
        "Pay is per year; hourly, daily and monthly pay was converted at 2,080 hours, "
        "260 days or 12 months a year. Salaries Adzuna estimated were not used.",
    ]
    country_currency = SUPPORTED_COUNTRIES.get(request.country_code, ("", request.currency))[1]
    if market.salary.currency != country_currency:
        units = FX_UNITS_PER_USD[country_currency] / FX_UNITS_PER_USD[market.salary.currency]
        notes.append(
            f"Salaries were converted from {country_currency} at a fixed rate: "
            f"1 {market.salary.currency} = {units:,.2f} {country_currency}."
        )
    if request.seniority is None:
        notes.append("All seniority levels are included.")
    if not request.is_clear:
        notes.append("Some details were still unclear after the questions, so defaults were used.")
    if state["retry_count"]:
        notes.append(
            f"The search was widened {state['retry_count']} time(s) because there were fewer "
            f"than {MIN_CANDIDATES} candidates."
        )
    if market.candidates > market.sent_for_analysis:
        notes.append(f"Only the newest {market.sent_for_analysis} candidates were analysed.")
    if market.analysed < market.sent_for_analysis:
        notes.append(f"{market.analysed} of {market.sent_for_analysis} postings were analysed.")
    notes.append(
        "Skills come from the short extract of each ad the job API shares (about 500 "
        "characters), so skill shares understate how often a skill is asked for."
    )
    notes.append("The outlook reads demand from postings; it cannot see how many candidates exist.")
    return notes


def sample_note(market: MarketStats) -> list[str]:
    """How the weekly rate was estimated when the searches stopped before the oldest ads."""
    if not (market.relevant and volume_is_estimated(market)):
        return []
    demand = market.demand
    return [
        f"Adzuna lists {count(demand.matching_total)} matching ads for these searches over the "
        f"last {demand.window_days} days (an ad found by two searches counts twice), but only "
        f"the newest {count(market.postings_fetched)} were downloaded. The weekly rate scales "
        "each search's count by the share of its own downloads that were unique, matched the "
        "title and were judged relevant, which assumes older ads are like newer ones. Skills, "
        "salaries and employers come from the downloaded postings only."
    ]


def search_area(search_plan: SearchPlan, request: ParsedRequest) -> str:
    """The area the numbers cover, after any widening: 'Bangalore (within 50 km)'."""
    country = SUPPORTED_COUNTRIES.get(request.country_code, (request.country_code.upper(), ""))[0]
    if not search_plan.where:
        return f"all of {country}"
    if search_plan.distance_km:
        return f"{search_plan.where} (within {search_plan.distance_km} km)"
    return search_plan.where


def describe(prose: BriefProse | None, replaced: int, market: MarketStats) -> str:
    """The run note: whose words the brief uses and how many pieces were replaced."""
    if not market.relevant:
        return "write_brief: no relevant postings, template brief explains why -> render"
    if prose is None:
        return "write_brief: models unavailable, template prose used -> render"
    return f"write_brief: model wording used, {replaced} piece(s) failed the checks -> render"
