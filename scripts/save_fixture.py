"""Save raw Adzuna responses for the two sample requests into tests/fixtures/.

Needs ADZUNA_APP_ID and ADZUNA_APP_KEY. Run from the repo root: python scripts/save_fixture.py
The saved pages let tests and --offline runs work without calling Adzuna. Links are saved
without Adzuna's tracking parameters, which contain the app id.
"""

import asyncio
import json
import logging
from dataclasses import asdict

from scout import config
from scout.adzuna import AdzunaClient, SearchParams, public_url

logger = logging.getLogger(__name__)

FIXTURE_DIR = config.PROJECT_ROOT / "tests" / "fixtures"

FIXTURES = {
    "data-analyst-bangalore": SearchParams(
        title="Data Analyst",
        where="Bangalore",
        country="in",
        max_days_old=config.DEFAULT_MAX_DAYS_OLD,
        max_results=config.TARGET_COUNT,
        distance_km=config.CITY_DISTANCE_KM,
    ),
    # Texas is a whole state, so no radius is sent (section 19).
    "software-engineer-texas": SearchParams(
        title="Software Engineer",
        where="Texas",
        country="us",
        max_days_old=config.DEFAULT_MAX_DAYS_OLD,
        max_results=config.TARGET_COUNT,
    ),
}


async def save_all() -> None:
    """Fetch each fixture search once and write its raw pages to a JSON file."""
    async with AdzunaClient() as client:
        for name, params in FIXTURES.items():
            pages = await client.fetch_pages(params)
            for page in pages:
                for result in page.get("results", []):
                    result["redirect_url"] = public_url(result.get("redirect_url", ""))
            path = FIXTURE_DIR / f"{name}.json"
            path.write_text(json.dumps({"params": asdict(params), "pages": pages}, indent=2))
            results = sum(len(page.get("results", [])) for page in pages)
            logger.info("Saved %d results in %d pages to %s", results, len(pages), path)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    asyncio.run(save_all())
