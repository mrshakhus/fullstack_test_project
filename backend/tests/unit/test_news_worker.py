from unittest.mock import AsyncMock, create_autospec

import httpx
import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app import news_worker
from app.api.news.feeds import FEEDS, NASA_TECHNOLOGY_FEED
from app.api.news.ingestion import CollectionResult
from app.config.base import NewsWorkerSettings, Settings
from app.db.session import Database


@pytest.mark.parametrize(
    ("result", "expected_code"),
    [
        pytest.param(
            CollectionResult(feeds_read=6, articles_added=0, unavailable_feeds=()),
            0,
            id="no-new-articles",
        ),
        pytest.param(
            CollectionResult(
                feeds_read=5, articles_added=1, unavailable_feeds=(NASA_TECHNOLOGY_FEED.id,)
            ),
            0,
            id="partial-rss-failure",
        ),
        pytest.param(
            CollectionResult(
                feeds_read=0, articles_added=0, unavailable_feeds=tuple(feed.id for feed in FEEDS)
            ),
            1,
            id="all-feeds-unavailable",
        ),
    ],
)
def test_collect_only_reports_result_and_exit_status(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    result: CollectionResult,
    expected_code: int,
) -> None:
    """Команда сообщает итог сбора; только полный отказ лент даёт ненулевой код."""
    collect = AsyncMock(return_value=result)
    monkeypatch.setattr(news_worker, "_collect", collect)
    caplog.set_level("INFO", logger=news_worker.__name__)

    assert news_worker.main(["--collect-only"]) == expected_code
    collect.assert_awaited_once_with()
    assert len(caplog.messages) == 1
    assert f"feeds_read={result.feeds_read} articles_added={result.articles_added}" in caplog.text
    assert (",".join(result.unavailable_feeds) or "none") in caplog.text


def test_collect_only_fails_without_exposing_database_diagnostics(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Ошибка БД даёт код 1 и не раскрывает исходную диагностику в логе."""
    monkeypatch.setattr(
        news_worker, "_collect", AsyncMock(side_effect=SQLAlchemyError("Raw database diagnostic"))
    )

    assert news_worker.main(["--collect-only"]) == 1
    assert caplog.messages == ["News collection failed: reason=SQLAlchemyError"]


def test_collect_closes_http_client_and_engine_when_collection_fails(
    monkeypatch: pytest.MonkeyPatch, synthetic_worker_settings: NewsWorkerSettings
) -> None:
    """При ошибке внутри сбора команда завершается с кодом 1 и закрывает оба ресурса."""
    engine = create_autospec(AsyncEngine, instance=True, spec_set=True)
    dispose: AsyncMock = engine.dispose
    session_factory: async_sessionmaker[AsyncSession] = create_autospec(
        async_sessionmaker, instance=True, spec_set=True
    )

    def reject_request(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected RSS request: {request.url}")

    client = httpx.AsyncClient(transport=httpx.MockTransport(reject_request))

    async def fail_collection(
        active_client: httpx.AsyncClient, sessions: async_sessionmaker[AsyncSession]
    ) -> CollectionResult:
        assert active_client is client
        assert not active_client.is_closed
        assert sessions is session_factory
        raise SQLAlchemyError("Synthetic collection failure")

    def create_test_database(settings: Settings) -> Database:
        assert settings is synthetic_worker_settings
        return Database(engine, session_factory)

    monkeypatch.setattr(news_worker, "load_news_worker_settings", lambda: synthetic_worker_settings)
    monkeypatch.setattr(news_worker, "create_database", create_test_database)
    monkeypatch.setattr(news_worker, "create_rss_client", lambda: client)
    monkeypatch.setattr(news_worker, "collect_news_once", fail_collection)

    assert news_worker.main(["--collect-only"]) == 1
    assert client.is_closed
    dispose.assert_awaited_once_with()
