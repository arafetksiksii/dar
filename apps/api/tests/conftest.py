from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def no_real_models(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A webhook starts an agent turn; no test may reach a real model, so turns fail unless faked."""
    from dar_api.modules.agent import turn
    from dar_api.modules.agent.providers import NotConfigured

    def refuse() -> None:
        raise NotConfigured("tests never call a real model")

    monkeypatch.setattr(turn, "current_models", refuse)
    yield
