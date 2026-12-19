from unittest.mock import AsyncMock, create_autospec

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app import news_worker
from app.api.news.cloudflare import CloudflareNewsTopicError
from app.api.news.feeds import FEEDS, NASA_TECHNOLOGY_FEED
from app.api.news.ingestion import CollectionResult, NewsTopicAssignmentResult
from app.config.base import NewsWorkerSettings, Settings
from app.db.session import Database


def _with_cloudflare(settings: NewsWorkerSettings) -> NewsWorkerSettings:
    return settings.model_copy(
        update={
            "cloudflare_account_id": "synthetic-account-id",
            "cloudflare_api_token": SecretStr("synthetic-cloudflare-token"),
        }
    )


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


@pytest.mark.parametrize(
    ("collection_result", "topics_result", "argv", "expected_max_batches", "expected_code"),
    [
        pytest.param(
            CollectionResult(feeds_read=6, articles_added=2, unavailable_feeds=()),
            NewsTopicAssignmentResult(batches_processed=1, articles_updated=2),
            ["--collect-and-process", "--max-batches", "2"],
            2,
            0,
            id="explicit-max-batches",
        ),
        pytest.param(
            CollectionResult(feeds_read=6, articles_added=0, unavailable_feeds=()),
            NewsTopicAssignmentResult(batches_processed=0, articles_updated=0),
            ["--collect-and-process"],
            None,
            0,
            id="all-pending-by-default",
        ),
        pytest.param(
            CollectionResult(
                feeds_read=0,
                articles_added=0,
                unavailable_feeds=tuple(feed.id for feed in FEEDS),
            ),
            NewsTopicAssignmentResult(batches_processed=1, articles_updated=2),
            ["--collect-and-process"],
            None,
            1,
            id="all-feeds-unavailable",
        ),
    ],
)
def test_collect_and_process_reports_results_and_exit_status(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    collection_result: CollectionResult,
    topics_result: NewsTopicAssignmentResult,
    argv: list[str],
    expected_max_batches: int | None,
    expected_code: int,
) -> None:
    """Режим --collect-and-process сообщает итоги сбора и разметки и код по доступности лент."""
    run_once = AsyncMock(return_value=(collection_result, topics_result))
    monkeypatch.setattr(news_worker, "_run_once", run_once)
    caplog.set_level("INFO", logger=news_worker.__name__)

    assert news_worker.main(argv) == expected_code
    run_once.assert_awaited_once_with(expected_max_batches)
    assert len(caplog.messages) == 2
    assert f"feeds_read={collection_result.feeds_read}" in caplog.text
    assert f"batches_processed={topics_result.batches_processed}" in caplog.text
    assert f"articles_updated={topics_result.articles_updated}" in caplog.text


@pytest.mark.parametrize(
    ("account_id", "api_token"),
    [
        pytest.param(None, SecretStr("synthetic-cloudflare-token"), id="missing-account-id"),
        pytest.param("synthetic-account-id", None, id="missing-api-token"),
    ],
)
def test_collect_and_process_requires_cloudflare_settings_before_creating_resources(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    synthetic_worker_settings: NewsWorkerSettings,
    account_id: str | None,
    api_token: SecretStr | None,
) -> None:
    """--collect-and-process без Cloudflare-настроек завершается кодом 1 до создания ресурсов."""
    settings = synthetic_worker_settings.model_copy(
        update={"cloudflare_account_id": account_id, "cloudflare_api_token": api_token}
    )

    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Resource creation is not allowed without Cloudflare settings")

    monkeypatch.setattr(news_worker, "load_news_worker_settings", lambda: settings)
    monkeypatch.setattr(news_worker, "create_database", forbidden)
    monkeypatch.setattr(news_worker, "create_rss_client", forbidden)
    monkeypatch.setattr(news_worker, "create_cloudflare_client", forbidden)

    assert news_worker.main(["--collect-and-process"]) == 1
    assert caplog.messages == ["News worker failed: reason=MissingCloudflareSettings"]


def test_collect_and_process_closes_clients_and_engine_after_success(
    monkeypatch: pytest.MonkeyPatch, synthetic_worker_settings: NewsWorkerSettings
) -> None:
    """--collect-and-process передаёт настройки и max_batches в разметку и закрывает все ресурсы."""
    settings = _with_cloudflare(synthetic_worker_settings)
    engine = create_autospec(AsyncEngine, instance=True, spec_set=True)
    dispose: AsyncMock = engine.dispose
    session_factory: async_sessionmaker[AsyncSession] = create_autospec(
        async_sessionmaker, instance=True, spec_set=True
    )

    def reject_request(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected HTTP request: {request.url}")

    rss_client = httpx.AsyncClient(transport=httpx.MockTransport(reject_request))
    cloudflare_client = httpx.AsyncClient(transport=httpx.MockTransport(reject_request))
    collection_result = CollectionResult(feeds_read=6, articles_added=2, unavailable_feeds=())
    topics_result = NewsTopicAssignmentResult(batches_processed=1, articles_updated=2)

    async def fake_collect(
        active_client: httpx.AsyncClient, sessions: async_sessionmaker[AsyncSession]
    ) -> CollectionResult:
        assert active_client is rss_client
        assert not active_client.is_closed
        assert sessions is session_factory
        return collection_result

    async def fake_assign(
        active_client: httpx.AsyncClient,
        sessions: async_sessionmaker[AsyncSession],
        *,
        account_id: str,
        api_token: SecretStr,
        max_batches: int | None,
    ) -> NewsTopicAssignmentResult:
        assert active_client is cloudflare_client
        assert not active_client.is_closed
        assert sessions is session_factory
        assert account_id == settings.cloudflare_account_id
        assert api_token == settings.cloudflare_api_token
        assert max_batches == 2
        return topics_result

    def create_test_database(active_settings: Settings) -> Database:
        assert active_settings is settings
        return Database(engine, session_factory)

    monkeypatch.setattr(news_worker, "load_news_worker_settings", lambda: settings)
    monkeypatch.setattr(news_worker, "create_database", create_test_database)
    monkeypatch.setattr(news_worker, "create_rss_client", lambda: rss_client)
    monkeypatch.setattr(news_worker, "create_cloudflare_client", lambda: cloudflare_client)
    monkeypatch.setattr(news_worker, "collect_news_once", fake_collect)
    monkeypatch.setattr(news_worker, "assign_pending_news_topics", fake_assign)

    assert news_worker.main(["--collect-and-process", "--max-batches", "2"]) == 0
    assert rss_client.is_closed
    assert cloudflare_client.is_closed
    dispose.assert_awaited_once_with()


def test_collect_and_process_closes_clients_and_engine_when_topic_assignment_fails(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    synthetic_worker_settings: NewsWorkerSettings,
) -> None:
    """Ошибка Cloudflare в --collect-and-process даёт код 1 и закрывает клиенты и движок."""
    settings = _with_cloudflare(synthetic_worker_settings)
    engine = create_autospec(AsyncEngine, instance=True, spec_set=True)
    dispose: AsyncMock = engine.dispose
    session_factory: async_sessionmaker[AsyncSession] = create_autospec(
        async_sessionmaker, instance=True, spec_set=True
    )

    def reject_request(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected HTTP request: {request.url}")

    rss_client = httpx.AsyncClient(transport=httpx.MockTransport(reject_request))
    cloudflare_client = httpx.AsyncClient(transport=httpx.MockTransport(reject_request))

    async def fake_collect(
        active_client: httpx.AsyncClient, sessions: async_sessionmaker[AsyncSession]
    ) -> CollectionResult:
        assert active_client is rss_client
        assert sessions is session_factory
        return CollectionResult(feeds_read=6, articles_added=1, unavailable_feeds=())

    async def fail_assignment(
        active_client: httpx.AsyncClient,
        sessions: async_sessionmaker[AsyncSession],
        *,
        account_id: str,
        api_token: SecretStr,
        max_batches: int | None,
    ) -> NewsTopicAssignmentResult:
        assert active_client is cloudflare_client
        assert sessions is session_factory
        raise CloudflareNewsTopicError("Synthetic provider failure")

    def create_test_database(active_settings: Settings) -> Database:
        assert active_settings is settings
        return Database(engine, session_factory)

    monkeypatch.setattr(news_worker, "load_news_worker_settings", lambda: settings)
    monkeypatch.setattr(news_worker, "create_database", create_test_database)
    monkeypatch.setattr(news_worker, "create_rss_client", lambda: rss_client)
    monkeypatch.setattr(news_worker, "create_cloudflare_client", lambda: cloudflare_client)
    monkeypatch.setattr(news_worker, "collect_news_once", fake_collect)
    monkeypatch.setattr(news_worker, "assign_pending_news_topics", fail_assignment)

    assert news_worker.main(["--collect-and-process"]) == 1
    assert rss_client.is_closed
    assert cloudflare_client.is_closed
    dispose.assert_awaited_once_with()
    assert caplog.messages == ["News worker failed: reason=CloudflareNewsTopicError"]


@pytest.mark.parametrize(
    ("topics_result", "argv", "expected_max_batches"),
    [
        pytest.param(
            NewsTopicAssignmentResult(batches_processed=1, articles_updated=2),
            ["--process-only", "--max-batches", "2"],
            2,
            id="explicit-max-batches",
        ),
        pytest.param(
            NewsTopicAssignmentResult(batches_processed=0, articles_updated=0),
            ["--process-only"],
            None,
            id="all-pending-by-default",
        ),
    ],
)
def test_process_only_reports_result_and_exit_status(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    topics_result: NewsTopicAssignmentResult,
    argv: list[str],
    expected_max_batches: int | None,
) -> None:
    """Режим --process-only логирует итог разметки и возвращает 0 без сбора RSS."""
    process_only = AsyncMock(return_value=topics_result)
    monkeypatch.setattr(news_worker, "_run_process_only", process_only)
    caplog.set_level("INFO", logger=news_worker.__name__)

    assert news_worker.main(argv) == 0
    process_only.assert_awaited_once_with(expected_max_batches)
    assert len(caplog.messages) == 1
    assert f"batches_processed={topics_result.batches_processed}" in caplog.text
    assert f"articles_updated={topics_result.articles_updated}" in caplog.text


def test_process_only_requires_cloudflare_settings_before_creating_resources(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    synthetic_worker_settings: NewsWorkerSettings,
) -> None:
    """--process-only без Cloudflare-настроек завершается кодом 1 до создания ресурсов."""

    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Resource creation is not allowed without Cloudflare settings")

    monkeypatch.setattr(news_worker, "load_news_worker_settings", lambda: synthetic_worker_settings)
    monkeypatch.setattr(news_worker, "create_database", forbidden)
    monkeypatch.setattr(news_worker, "create_cloudflare_client", forbidden)
    monkeypatch.setattr(news_worker, "create_rss_client", forbidden)

    assert news_worker.main(["--process-only"]) == 1
    assert caplog.messages == ["News worker failed: reason=MissingCloudflareSettings"]


def test_process_only_does_not_collect_and_closes_client_and_engine(
    monkeypatch: pytest.MonkeyPatch, synthetic_worker_settings: NewsWorkerSettings
) -> None:
    """--process-only размечает статьи без сбора RSS и закрывает клиент и движок."""
    settings = _with_cloudflare(synthetic_worker_settings)
    engine = create_autospec(AsyncEngine, instance=True, spec_set=True)
    dispose: AsyncMock = engine.dispose
    session_factory: async_sessionmaker[AsyncSession] = create_autospec(
        async_sessionmaker, instance=True, spec_set=True
    )

    def reject_request(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected HTTP request: {request.url}")

    cloudflare_client = httpx.AsyncClient(transport=httpx.MockTransport(reject_request))
    expected_result = NewsTopicAssignmentResult(batches_processed=1, articles_updated=2)

    async def fake_assign(
        active_client: httpx.AsyncClient,
        sessions: async_sessionmaker[AsyncSession],
        *,
        account_id: str,
        api_token: SecretStr,
        max_batches: int | None,
    ) -> NewsTopicAssignmentResult:
        assert active_client is cloudflare_client
        assert not active_client.is_closed
        assert sessions is session_factory
        assert account_id == settings.cloudflare_account_id
        assert api_token == settings.cloudflare_api_token
        assert max_batches == 2
        return expected_result

    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("RSS collection must not run in --process-only mode")

    def create_test_database(active_settings: Settings) -> Database:
        assert active_settings is settings
        return Database(engine, session_factory)

    monkeypatch.setattr(news_worker, "load_news_worker_settings", lambda: settings)
    monkeypatch.setattr(news_worker, "create_database", create_test_database)
    monkeypatch.setattr(news_worker, "create_cloudflare_client", lambda: cloudflare_client)
    monkeypatch.setattr(news_worker, "create_rss_client", forbidden)
    monkeypatch.setattr(news_worker, "collect_news_once", forbidden)
    monkeypatch.setattr(news_worker, "assign_pending_news_topics", fake_assign)

    assert news_worker.main(["--process-only", "--max-batches", "2"]) == 0
    assert cloudflare_client.is_closed
    dispose.assert_awaited_once_with()


def test_process_only_closes_client_and_engine_when_assignment_fails(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    synthetic_worker_settings: NewsWorkerSettings,
) -> None:
    """Ошибка Cloudflare в --process-only даёт код 1 и закрывает клиент и движок."""
    settings = _with_cloudflare(synthetic_worker_settings)
    engine = create_autospec(AsyncEngine, instance=True, spec_set=True)
    dispose: AsyncMock = engine.dispose
    session_factory: async_sessionmaker[AsyncSession] = create_autospec(
        async_sessionmaker, instance=True, spec_set=True
    )

    def reject_request(request: httpx.Request) -> httpx.Response:
        raise AssertionError(f"Unexpected HTTP request: {request.url}")

    cloudflare_client = httpx.AsyncClient(transport=httpx.MockTransport(reject_request))

    async def fail_assignment(
        active_client: httpx.AsyncClient,
        sessions: async_sessionmaker[AsyncSession],
        *,
        account_id: str,
        api_token: SecretStr,
        max_batches: int | None,
    ) -> NewsTopicAssignmentResult:
        assert active_client is cloudflare_client
        assert not active_client.is_closed
        assert sessions is session_factory
        raise CloudflareNewsTopicError("Synthetic provider failure")

    def create_test_database(active_settings: Settings) -> Database:
        assert active_settings is settings
        return Database(engine, session_factory)

    monkeypatch.setattr(news_worker, "load_news_worker_settings", lambda: settings)
    monkeypatch.setattr(news_worker, "create_database", create_test_database)
    monkeypatch.setattr(news_worker, "create_cloudflare_client", lambda: cloudflare_client)
    monkeypatch.setattr(news_worker, "assign_pending_news_topics", fail_assignment)

    assert news_worker.main(["--process-only"]) == 1
    assert cloudflare_client.is_closed
    dispose.assert_awaited_once_with()
    assert caplog.messages == ["News worker failed: reason=CloudflareNewsTopicError"]


@pytest.mark.parametrize(
    "argv",
    [
        pytest.param([], id="missing-mode"),
        pytest.param(["--collect-and-process", "--collect-only"], id="both-modes"),
        pytest.param(["--collect-and-process", "--max-batches", "0"], id="zero-batches"),
        pytest.param(["--collect-and-process", "--max-batches", "-1"], id="negative-batches"),
        pytest.param(["--collect-only", "--max-batches", "1"], id="collect-with-batches"),
        pytest.param(["--process-only", "--collect-only"], id="process-only-and-collect-only"),
        pytest.param(["--process-only", "--max-batches", "0"], id="process-only-zero-batches"),
    ],
)
def test_invalid_cli_arguments_exit_with_parser_error(argv: list[str]) -> None:
    """Некорректный выбор режима или лимита пачек отклоняется парсером аргументов."""
    with pytest.raises(SystemExit) as error:
        news_worker.main(argv)

    assert error.value.code == 2
