"""Fake models for tests: deterministic stand-ins for llm.get_structured and llm.get_tool_model.

Each fake reads the same tagged prompt text the real model receives, so the tests also check
that nodes send what prompts.py promises. Swap a responder to simulate a failure.
"""

import json
import re
from collections.abc import Callable
from typing import Any

import pytest
from langchain_core.messages import AIMessage, BaseMessage

from scout import llm
from scout.schemas import (
    Ambiguity,
    BatchExtraction,
    BriefProse,
    InsightSentence,
    IntakeResult,
    ParsedRequest,
    PostingExtraction,
    SearchPlan,
)

Responder = Callable[[list[BaseMessage]], Any]

ROLE_QUESTION = "Which kind of engineer do you mean?"
PLACE_QUESTION = "All of Texas, or a city such as Austin?"
COUNTRY_QUESTION = "That country is not covered. Which country should I use?"
# place -> (where, scope, country, currency, aliases)
PLACES = {
    "bangalore": ("Bangalore", "city", "in", "INR", ["Bengaluru"]),
    "austin": ("Austin", "city", "us", "USD", []),
    "texas": ("Texas", "region", "us", "USD", []),
    "india": ("", "country", "in", "INR", []),
    "lagos": ("Lagos", "city", "ng", "NGN", []),
}
KNOWN_SKILLS = ["SQL", "Python", "Excel", "Power BI", "Tableau", "AWS", "Java", "PostgreSQL"]


class FakeModel:
    """A runnable whose ainvoke returns the responder's result, or raises it if it is an error."""

    def __init__(self, responder: Responder) -> None:
        self.responder = responder

    async def ainvoke(self, messages: list[BaseMessage], config: Any = None) -> Any:
        result = self.responder(messages)
        if isinstance(result, Exception):
            raise result
        return result


class FakeLLM:
    """Answers every model call in the graph with plain functions that tests can swap."""

    def __init__(self) -> None:
        self.responders: dict[type, Responder] = {
            IntakeResult: fake_intake,
            SearchPlan: fake_plan,
            BatchExtraction: fake_analyse,
            BriefProse: fake_brief,
        }
        self.tool_responder: Responder = fake_tool_calls
        self.calls: list[str] = []

    def install(self, monkeypatch: pytest.MonkeyPatch) -> "FakeLLM":
        monkeypatch.setattr(llm, "get_structured", self.get_structured)
        monkeypatch.setattr(llm, "get_tool_model", self.get_tool_model)
        return self

    def get_structured(self, schema: type) -> FakeModel:
        self.calls.append(schema.__name__)
        return FakeModel(self.responders[schema])

    def get_tool_model(self) -> FakeModel:
        self.calls.append("tools")
        return FakeModel(self.tool_responder)

    def fail_everything(self) -> None:
        """Make every model call fail, as if both providers were down."""
        error = RuntimeError("both models are down")
        for schema in self.responders:
            self.responders[schema] = lambda _messages: error
        self.tool_responder = lambda _messages: error


def tagged(text: str, tag: str) -> str:
    """The text between <tag ...> and </tag>."""
    match = re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", text, re.DOTALL)
    return match.group(1).strip() if match else ""


def fake_intake(messages: list[BaseMessage]) -> IntakeResult:
    """Clear for known cities; asks about a bare 'Engineer', 'Texas' and unsupported countries.

    Reads the option sentences the web form adds, e.g. 'Data Analyst, Bangalore. Salaries in USD.'
    """
    human = messages[-1].content
    first, *options = tagged(human, "request").rstrip(".").split(". ")
    role, _, place = (part.strip() for part in first.partition(","))
    codes = [option.removeprefix("Salaries in ") for option in options]
    chosen_currency = next((code for code in codes if code.isupper() and len(code) == 3), None)
    answers = dict(re.findall(r"Q: (.*)\nA: (.*)", tagged(human, "answers")))
    answers = {q: a for q, a in answers.items() if a != "(no answer)"}
    questions = []
    if role.lower() == "engineer":
        if ROLE_QUESTION in answers:
            role = f"{answers[ROLE_QUESTION].title()} Engineer"
        else:
            questions.append(Ambiguity(topic="role", question=ROLE_QUESTION))
    for question in (PLACE_QUESTION, COUNTRY_QUESTION):
        if answers.get(question, "").lower() in PLACES:
            place = answers[question]
    where, scope, country, currency, aliases = PLACES[place.lower()]
    if place.lower() == "texas" and PLACE_QUESTION not in answers:
        questions.append(Ambiguity(topic="location", question=PLACE_QUESTION))
    if country == "ng":
        questions.append(Ambiguity(topic="location", question=COUNTRY_QUESTION))
    request = ParsedRequest(
        role=role, normalised_title=role.title(), location_raw=place, where=where,
        where_aliases=aliases, location_scope=scope, country_code=country,
        country_supported=country != "ng", currency=chosen_currency or currency,
        is_clear=not questions,
    )  # fmt: skip
    return IntakeResult(request=request, ambiguities=questions)


def fake_plan(messages: list[BaseMessage]) -> SearchPlan:
    """Two title variants and a broader title, from the request JSON in the prompt."""
    request = ParsedRequest.model_validate_json(tagged(messages[-1].content, "request"))
    title = request.normalised_title
    return SearchPlan(
        title_variants=[title, f"Lead {title}"],
        where=request.where,
        broader_titles=[title.split()[-1]],
        broader_where="Karnataka" if request.country_code == "in" else "Texas",
    )


def fake_tool_calls(messages: list[BaseMessage]) -> AIMessage:
    """One search_jobs call per planned title, as the real model is prompted to make."""
    stage = json.loads(messages[-1].content)
    plan = stage["plan"]
    calls = [
        {
            "name": "search_jobs",
            "id": f"round-{stage['round']}-call-{number}",
            "args": {
                "title": title,
                "where": plan["where"],
                "country": stage["country"],
                "max_days_old": plan["max_days_old"],
                "max_results": plan["target_count"],
                "distance_km": plan["distance_km"],
            },
        }
        for number, title in enumerate(plan["title_variants"])
    ]
    return AIMessage(content="", tool_calls=calls)


def fake_analyse(messages: list[BaseMessage]) -> BatchExtraction:
    """Relevant when the title shares the role's last word; skills found by name in the text."""
    human = messages[-1].content
    role_word = re.search(r"Requested role: (.*?) \(", human).group(1).split()[-1].lower()
    rows = []
    for posting_id, block in re.findall(r'<posting id="([^"]+)">(.*?)</posting>', human, re.DOTALL):
        title = re.search(r"Title: (.*)", block).group(1)
        skills = [skill for skill in KNOWN_SKILLS if skill.lower() in block.lower()]
        rows.append(
            PostingExtraction(
                posting_id=posting_id,
                relevant=role_word in title.lower(),
                seniority="senior" if "senior" in title.lower() else "mid",
                skills=skills,
                pay_period_hint="unknown",
            )
        )
    return BatchExtraction(extractions=rows)


def fake_brief(messages: list[BaseMessage]) -> BriefProse:
    """Reuses the drafts' own wording, as a careful model would."""
    data = json.loads(tagged(messages[-1].content, "brief_data"))
    skills = ", ".join(data["lead_skill_choices"][:3])
    action = "Lead with" if data["skills_evidence"] == "solid" else "Start from the most mentioned:"
    return BriefProse(
        summary=f"Hiring brief for {data['role']}. {action} {skills}.",
        insight_sentences=[
            InsightSentence(metric_key=draft["metric_key"], text=draft["text"])
            for draft in data["insight_drafts"]
        ],
        outlook_reason="Based on the demand signals.",
        lead_skills=data["lead_skill_choices"][:3],
        job_title=data["top_titles"][0] if data["top_titles"] else data["role"],
    )
