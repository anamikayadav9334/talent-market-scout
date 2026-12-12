"""intake: turn the raw request and any answers into a ParsedRequest and pending questions.

Reads raw_request, clarifications and prefs. Writes request, pending_questions, run_notes and,
on failure, errors. Questions are written here, not in clarify, because a resumed node re-runs
from its first line and clarify must have no side effects before interrupt().

The model reads the request; Python then checks the facts it can check (supported country,
currency, whether questions remain). If both models fail, a simple parser keeps the run going.
"""

import logging

from scout import config, llm, prompts
from scout.routing import route_after_intake
from scout.schemas import QA, Ambiguity, IntakeResult, ParsedRequest, UserPrefs
from scout.state import AgentState

logger = logging.getLogger(__name__)


async def intake(state: AgentState) -> dict:
    """Parse the request, settle it with Python checks, and say what happens next."""
    raw_request = state["raw_request"][: config.MAX_REQUEST_CHARS]
    notes, errors = [], []
    if len(state["raw_request"]) > config.MAX_REQUEST_CHARS:
        notes.append(f"intake: request cut to {config.MAX_REQUEST_CHARS} characters")
    messages = prompts.intake_messages(raw_request, state["clarifications"], state["prefs"])
    try:
        result = await llm.get_structured(IntakeResult).ainvoke(messages)
    except Exception as error:
        logger.warning("intake model call failed: %s", error)
        errors.append(f"intake: the models were unavailable ({error}); used a simple parser")
        result = fallback_intake(raw_request, state["clarifications"], state["prefs"])

    request, questions = settle_request(result)
    next_step = route_after_intake({**state, "request": request})
    notes.append(f"intake: {describe(request, questions)} -> {next_step}")
    return {
        "request": request,
        "pending_questions": questions,
        "run_notes": notes,
        "errors": errors,
    }


def settle_request(result: IntakeResult) -> tuple[ParsedRequest, list[str]]:
    """Apply the checks Python can make, so routing never rests on the model's word alone."""
    request = result.request
    country_code = request.country_code.lower().strip()
    supported = country_code in config.SUPPORTED_COUNTRIES
    currency = request.currency.upper().strip()
    if currency not in config.FX_UNITS_PER_USD:
        currency = config.SUPPORTED_COUNTRIES.get(country_code, ("", "USD"))[1]

    questions = [ambiguity.question for ambiguity in result.ambiguities]
    if not supported and not any(a.topic == "location" for a in result.ambiguities):
        questions.append(
            f"The job data does not cover '{request.location_raw}'. Which of these countries "
            f"should I search instead: {prompts.supported_countries()}?"
        )
    questions = questions[: config.MAX_QUESTIONS]
    settled = request.model_copy(
        update={
            "country_code": country_code,
            "country_supported": supported,
            "currency": currency,
            "is_clear": not questions,
        }
    )
    return settled, questions


def describe(request: ParsedRequest, questions: list[str]) -> str:
    """One line for the decision trail."""
    place = request.where or request.location_raw or "no location"
    if not questions:
        return f"clear: {request.normalised_title} in {place} ({request.country_code})"
    return f"{len(questions)} question(s) to ask about {request.normalised_title} in {place}"


def fallback_intake(
    raw_request: str, clarifications: list[QA], prefs: UserPrefs | None
) -> IntakeResult:
    """Parse 'role, place' without a model; find the country by name in the request or answers.

    Used only when both models fail, so the graph still reaches END (invariant 6).
    """
    role, _, place = (part.strip() for part in raw_request.partition(","))
    text = " ".join([raw_request, *(qa.answer for qa in clarifications)]).lower()
    country_code = next(
        (code for code, (name, _) in config.SUPPORTED_COUNTRIES.items() if name.lower() in text),
        prefs.country_code if prefs else None,
    )
    country_name = config.SUPPORTED_COUNTRIES.get(country_code or "", ("", "USD"))[0]
    is_country = place.lower() == country_name.lower()
    ambiguities = []
    if not role:
        ambiguities.append(Ambiguity(topic="role", question="Which job role should I research?"))
    if not country_code:
        ambiguities.append(Ambiguity(topic="location", question=f"Which country is '{place}' in?"))
    request = ParsedRequest(
        role=role,
        normalised_title=role.title(),
        location_raw=place,
        where="" if is_country else place,
        location_scope="country" if is_country else "city",
        country_code=country_code or "",
        country_supported=bool(country_code),
        currency=config.SUPPORTED_COUNTRIES.get(country_code or "", ("", "USD"))[1],
        is_clear=not ambiguities,
    )
    return IntakeResult(request=request, ambiguities=ambiguities)
