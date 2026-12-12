"""clarify: pause the graph and ask the user the pending questions (human in the loop).

Reads pending_questions, clarifications, clarify_rounds. Writes clarifications,
clarify_rounds, run_notes. Nothing before interrupt() has side effects, because the node
re-runs from its first line when the graph resumes with Command(resume=answers).
"""

from langgraph.types import interrupt

from scout.schemas import QA
from scout.state import AgentState


async def clarify(state: AgentState) -> dict:
    """Ask the questions; resume with a list of answers in the same order."""
    questions = state["pending_questions"]
    answers = interrupt({"questions": questions})
    answers = list(answers) + [""] * (len(questions) - len(answers))
    pairs = [
        QA(question=question, answer=str(answer).strip())
        for question, answer in zip(questions, answers, strict=False)
    ]
    rounds = state["clarify_rounds"] + 1
    note = f"clarify: round {rounds}, asked {len(pairs)} question(s) -> intake"
    return {
        "clarifications": state["clarifications"] + pairs,
        "clarify_rounds": rounds,
        "run_notes": [note],
    }
