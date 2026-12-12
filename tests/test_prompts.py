"""Optional live check of the intake prompt (section 25 #5): 8 labelled requests.

Skipped unless SCOUT_LIVE_TESTS=1, because each case is a real model call that uses quota:
    SCOUT_LIVE_TESTS=1 python -m pytest tests/test_prompts.py
A clear request must go straight to the search; an ambiguous one must ask 1-3 questions.
"""

import os

import pytest

from scout.config import MAX_QUESTIONS
from scout.nodes.intake import intake
from scout.state import initial_state

LABELLED_REQUESTS = [
    ("Data Analyst, Bangalore", True),
    ("Senior Software Engineer, London", True),
    ("Registered Nurse, Sydney", True),
    ("Accountant, Toronto", True),
    ("Engineer, Texas", False),  # which engineer; all of Texas or one city
    ("Manager, Washington", False),  # which manager; the state or the city
    ("Developer", False),  # no location at all
    ("Data Scientist, Lagos", False),  # Adzuna does not cover Nigeria
]

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(
        os.environ.get("SCOUT_LIVE_TESTS") != "1", reason="set SCOUT_LIVE_TESTS=1 to call models"
    ),
]


@pytest.mark.parametrize(("raw_request", "is_clear"), LABELLED_REQUESTS)
async def test_intake_judges_clear_and_ambiguous_requests(raw_request: str, is_clear: bool) -> None:
    update = await intake(initial_state(raw_request, "live-test"))

    assert not any("models were unavailable" in error for error in update.get("errors", []))
    assert update["request"].is_clear is is_clear, update["pending_questions"]
    if is_clear:
        assert update["pending_questions"] == []
    else:
        assert 1 <= len(update["pending_questions"]) <= MAX_QUESTIONS
