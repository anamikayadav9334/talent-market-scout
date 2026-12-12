"""Guards shared by every test: no real model keys and fake Adzuna keys, unless marked live."""

import pytest

from scout import config

MODEL_KEYS = {"GOOGLE_API_KEY", "GROQ_API_KEY"}


@pytest.fixture(autouse=True)
def no_real_services(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Hide model keys and use fake Adzuna keys, so a test can never spend real quota.

    A test that forgets to install tests.fakes.FakeLLM fails with MissingModelKeyError
    instead of calling a real model. Tests marked `live` opt out.
    """
    if request.node.get_closest_marker("live"):
        return
    real_get_secret = config.get_secret

    def without_model_keys(name: str) -> str | None:
        return None if name in MODEL_KEYS else real_get_secret(name)

    monkeypatch.setattr(config, "get_secret", without_model_keys)
    monkeypatch.setenv("ADZUNA_APP_ID", "test-id")
    monkeypatch.setenv("ADZUNA_APP_KEY", "test-key")
