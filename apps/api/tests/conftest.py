from collections.abc import Iterator

import pytest


@pytest.fixture(autouse=True)
def no_real_models(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """No test may reach a real model, so turns and listing copy fail unless a test fakes them."""
    from dar_api.modules.agent import turn
    from dar_api.modules.agent.providers import NotConfigured

    def refuse() -> None:
        raise NotConfigured("tests never call a real model")

    monkeypatch.setattr(turn, "current_models", refuse)
    from dar_api.modules.listings import content

    monkeypatch.setattr(content, "current_models", refuse)
    yield
