"""approve_plan: optional pause so a person can approve or edit the search plan.

Reads plan and plan_error. Writes plan, plan_error, run_notes. Resume with
{"approved": True} or {"plan": {fields to change}}. An edit is validated with
SearchPlan.model_validate; if it fails, plan_error sends the graph back here.
Nothing before interrupt() has side effects.
"""

from langgraph.types import interrupt
from pydantic import ValidationError

from scout.schemas import SearchPlan
from scout.state import AgentState


async def approve_plan(state: AgentState) -> dict:
    """Show the plan (and the last error, if any) and apply a valid edit."""
    current = state["plan"]
    assert current is not None, "approve_plan runs only after plan"
    decision = interrupt({"plan": current.model_dump(), "error": state["plan_error"]})
    changes = decision.get("plan") if isinstance(decision, dict) else None
    if not changes:
        return {"plan_error": None, "run_notes": ["approve_plan: plan approved as proposed"]}
    try:
        edited = SearchPlan.model_validate({**current.model_dump(), **changes})
    except ValidationError as error:
        message = plain_validation_message(error)
        return {"plan_error": message, "run_notes": [f"approve_plan: edit rejected ({message})"]}
    return {"plan": edited, "plan_error": None, "run_notes": ["approve_plan: plan edited"]}


def plain_validation_message(error: ValidationError) -> str:
    """Turn a Pydantic error into one readable line, e.g. 'title_variants: too short'."""
    parts = []
    for detail in error.errors():
        field = ".".join(str(part) for part in detail["loc"])
        parts.append(f"{field}: {detail['msg']}")
    return "; ".join(parts)
