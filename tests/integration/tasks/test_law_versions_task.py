"""The update task with real PostgreSQL; only the Sejm API is faked."""

from collections.abc import Iterator

import httpx
import pytest
from sqlalchemy import create_engine, text

from agents.law_versions import SejmActSource
from config.settings import get_settings
from tasks import law_versions as task
from tasks.celery_app import UPDATE_LAW_VERSIONS, app

pytestmark = pytest.mark.integration

LAW, FIRST = "ZZ/2000/2", "ZZ/2022/2"
HTML = (
    '<div class="unit unit_arti" data-id="arti_1"><h3>1.</h3>'
    '<div class="unit-inner"><div data-template="xText">Treść.</div></div></div>'
)


def _sejm(request: httpx.Request) -> httpx.Response:
    path = request.url.path.removeprefix("/eli/acts/")
    if path == f"{FIRST}/text.html":
        return httpx.Response(200, text=HTML)
    if path == FIRST:
        return httpx.Response(200, json={"legalStatusDate": "2022-01-01", "textHTML": True})
    if path == LAW:
        return httpx.Response(200, json={"title": "Ustawa z dnia 1 marca 2000 r. - Test."})
    return httpx.Response(404)


@pytest.fixture
def rows(owner_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("LAW_VERSIONS", f"ZZ/2000/404:{FIRST},{LAW}:{FIRST}")
    monkeypatch.setenv("SEJM_MIN_INTERVAL", "0.001")
    get_settings.cache_clear()
    client = httpx.Client(transport=httpx.MockTransport(_sejm))
    monkeypatch.setattr(task, "SejmActSource", lambda: SejmActSource(client))
    yield
    engine = create_engine(owner_url)
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM law_version WHERE law_key = :law"), {"law": LAW})
    engine.dispose()
    get_settings.cache_clear()


@pytest.mark.usefixtures("rows", "eager_celery")
def test_saves_each_law_and_goes_on_after_a_failure() -> None:
    assert app.tasks[UPDATE_LAW_VERSIONS].delay().get() == {"saved": 1, "unchanged": 0, "failed": 1}
