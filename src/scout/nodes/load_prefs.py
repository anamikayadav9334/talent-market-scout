"""load_prefs: read this user's remembered currency and country from the Store. No LLM.

Reads user_id. Writes prefs and a run note. intake uses prefs as defaults.
"""

from langgraph.store.base import BaseStore

from scout.schemas import UserPrefs
from scout.state import AgentState

PREFS_KEY = "preferences"


def prefs_namespace(user_id: str) -> tuple[str, str]:
    """Where one user's preferences live in the Store (render writes to the same place)."""
    return ("prefs", user_id)


async def load_prefs(state: AgentState, *, store: BaseStore) -> dict:
    """Load saved preferences, or empty ones for a new user."""
    item = await store.aget(prefs_namespace(state["user_id"]), PREFS_KEY)
    if item is None:
        return {"prefs": UserPrefs(), "run_notes": ["load_prefs: no saved preferences"]}
    prefs = UserPrefs.model_validate(item.value)
    note = f"load_prefs: using saved preferences {prefs.model_dump(exclude_none=True)}"
    return {"prefs": prefs, "run_notes": [note]}
