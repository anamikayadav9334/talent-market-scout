"""Command-line runner: start a request, answer any pause on stdin, print the brief.

Usage: python cli.py "Data Analyst, Bangalore" [--offline] [--user NAME] [--out FOLDER]
       [--approve-plan] [--verbose]

--offline replays the saved Adzuna responses in tests/fixtures, so no Adzuna key is needed
(the models still need a key). --user picks whose saved preferences are read and written.
--out chooses the folder for brief.json, brief.md and questions.md (default: output/...).

Each user action is one asyncio.run(...), the same way the Streamlit app calls the graph,
and every resume uses the same thread_id so the run continues where it paused.
"""

import argparse
import asyncio
import json
import logging
import sys
import uuid
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from scout import config
from scout.graph import build_graph, make_persistence
from scout.render import brief_markdown
from scout.state import initial_state

logger = logging.getLogger("scout.cli")


def main(argv: list[str] | None = None) -> int:
    """Run one request to the end, pausing for answers when the graph asks."""
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(levelname)s %(name)s: %(message)s",
    )
    graph = build_graph(*make_persistence())
    run_config: RunnableConfig = {
        "configurable": {
            "thread_id": str(uuid.uuid4()),
            "require_plan_approval": args.approve_plan,
            "offline": args.offline,
            "output_dir": args.out,
        },
        "max_concurrency": config.ANALYSE_MAX_CONCURRENCY,
    }
    graph_input: Any = initial_state(args.request, args.user)
    try:
        while True:
            result = asyncio.run(graph.ainvoke(graph_input, run_config, version="v2"))
            if not result.interrupts:
                break
            graph_input = Command(resume=answer_pause(result.interrupts[0].value))
    except Exception as error:
        logger.debug("Run failed", exc_info=True)
        print(f"\nThe run stopped because of an error: {error}", file=sys.stderr)
        return 1
    show_result(result.value)
    return 0


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    """Read the request and flags from the command line."""
    parser = argparse.ArgumentParser(description="Build a hiring brief from real job postings.")
    parser.add_argument("request", help='Role and location, e.g. "Data Analyst, Bangalore"')
    parser.add_argument(
        "--approve-plan", action="store_true", help="pause to approve or edit the search plan"
    )
    parser.add_argument(
        "--offline", action="store_true", help="use the saved Adzuna fixtures, not the live API"
    )
    parser.add_argument(
        "--user", default=config.DEFAULT_USER_ID, help="whose saved preferences to use"
    )
    parser.add_argument("--out", help="folder for the brief files (default: output/...)")
    parser.add_argument("--verbose", action="store_true", help="show progress logs")
    return parser.parse_args(argv)


def answer_pause(payload: dict[str, Any]) -> Any:
    """Collect the resume value for a pause: answers to questions, or a plan decision."""
    if "questions" in payload:
        print("\nA few questions before searching:")
        return [ask(f"{question}\n> ") for question in payload["questions"]]
    return review_plan(payload)


def review_plan(payload: dict[str, Any]) -> dict[str, Any]:
    """Show the plan; Enter approves it, a JSON object edits it."""
    print("\nSearch plan:")
    print(json.dumps(payload["plan"], indent=2))
    if payload.get("error"):
        print(f"\nThe last edit was not valid: {payload['error']}")
    while True:
        reply = ask("Press Enter to approve, or type JSON with the fields to change:\n> ")
        if not reply:
            return {"approved": True}
        try:
            return {"plan": json.loads(reply)}
        except json.JSONDecodeError:
            print('That was not valid JSON. Example: {"max_days_old": 14}')


def ask(prompt: str) -> str:
    """Read one line from stdin; a closed stdin counts as an empty answer."""
    try:
        return input(prompt).strip()
    except EOFError:
        return ""


def show_result(final_state: dict[str, Any]) -> None:
    """Print the decision trail, then the brief as Markdown (the same text as brief.md)."""
    trail = final_state["run_notes"]
    print("\nDecision trail:")
    for note in trail:
        print(f"  - {note}")
    postings = {posting.id: posting for posting in final_state["candidates"]}
    print()
    print(brief_markdown(final_state["brief"], postings, trail))


if __name__ == "__main__":
    sys.exit(main())
