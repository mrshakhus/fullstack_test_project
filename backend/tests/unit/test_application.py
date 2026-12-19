from unittest.mock import AsyncMock, Mock, create_autospec

import pytest
from pydantic import SecretStr, ValidationError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app import main
from app.config.base import ApiSettings, NewsWorkerSettings, Settings
from app.db.session import Database


def _new_database() -> tuple[Database, AsyncMock]:
    engine = create_autospec(AsyncEngine, instance=True, spec_set=True)
    dispose: AsyncMock = engine.dispose
    session_maker: async_sessionmaker[AsyncSession] = create_autospec(
        async_sessionmaker, instance=True, spec_set=True
    )
    return Database(engine=engine, session_maker=session_maker), dispose


@pytest.fixture
def database_resources() -> tuple[Database, AsyncMock]:
    return _new_database()


@pytest.fixture
def api_settings(synthetic_settings: Settings) -> ApiSettings:
    return ApiSettings.model_validate(
        synthetic_settings.model_dump()
        | {"guest_session_secret": SecretStr("synthetic-guest-key-only-for-unit-tests")}
    )


@pytest.fixture(autouse=True)
def database_factory(
    monkeypatch: pytest.MonkeyPatch, database_resources: tuple[Database, AsyncMock]
) -> Mock:
    database, _ = database_resources
    factory = Mock(spec=main.create_database, return_value=database)
    monkeypatch.setattr(main, "create_database", factory)
    return factory


@pytest.fixture(autouse=True)
def settings_loader(monkeypatch: pytest.MonkeyPatch, api_settings: ApiSettings) -> Mock:
    loader = Mock(spec=main.load_api_settings, return_value=api_settings)
    monkeypatch.setattr(main, "load_api_settings", loader)
    return loader


def test_creation_defers_configuration_and_database_resources(
    settings_loader: Mock, database_factory: Mock
) -> None:
    application = main.create_app()

    settings_loader.assert_not_called()
    database_factory.assert_not_called()
    assert not hasattr(application.state, "settings")
    assert not hasattr(application.state, "database")


async def test_lifespan_requires_a_signing_key_before_creating_database_resources(
    synthetic_settings: Settings, database_factory: Mock, settings_loader: Mock
) -> None:
    db_values = synthetic_settings.model_dump()
    settings_loader.side_effect = lambda: ApiSettings.model_validate(db_values)
    application = main.create_app()

    with pytest.raises(ValidationError) as error:
        async with application.router.lifespan_context(application):
            pytest.fail("Lifespan started without a signing key")

    assert [(item["loc"], item["type"]) for item in error.value.errors()] == [
        (("guest_session_secret",), "missing")
    ]
    database_factory.assert_not_called()


@pytest.mark.parametrize("secret", [None, "", "short"], ids=["null", "empty", "too-short"])
def test_api_settings_reject_invalid_signing_keys(
    synthetic_settings: Settings, secret: str | None
) -> None:
    values = synthetic_settings.model_dump() | {"guest_session_secret": secret}
    with pytest.raises(ValidationError) as error:
        ApiSettings.model_validate(values)

    assert [item["loc"] for item in error.value.errors()] == [("guest_session_secret",)]


@pytest.mark.parametrize("value", [None, "", "  "], ids=["unset", "empty", "blank"])
def test_news_worker_settings_allow_no_cloudflare_credentials(
    synthetic_worker_settings: NewsWorkerSettings,
    monkeypatch: pytest.MonkeyPatch,
    value: str | None,
) -> None:
    """Отсутствующие и пустые настройки Workers AI не мешают загрузке воркера."""
    if value is not None:
        monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", value)
        monkeypatch.setenv("CLOUDFLARE_API_TOKEN", value)

    settings = NewsWorkerSettings.model_validate(
        synthetic_worker_settings.model_dump(
            exclude={"cloudflare_account_id", "cloudflare_api_token"}
        )
    )

    assert settings.cloudflare_account_id is None
    assert settings.cloudflare_api_token is None


def test_news_worker_settings_read_cloudflare_credentials_and_mask_token(
    synthetic_worker_settings: NewsWorkerSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Account ID и токен читаются из окружения, токен не раскрывается в repr."""
    account_id = "synthetic-account-id"
    token = "synthetic-cloudflare-token-only-for-unit-tests"
    monkeypatch.setenv("CLOUDFLARE_ACCOUNT_ID", account_id)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", token)

    settings = NewsWorkerSettings.model_validate(
        synthetic_worker_settings.model_dump(
            exclude={"cloudflare_account_id", "cloudflare_api_token"}
        )
    )

    assert settings.cloudflare_account_id == account_id
    assert settings.cloudflare_api_token == SecretStr(token)
    assert token not in repr(settings)


@pytest.mark.parametrize("explicit_settings", [True, False], ids=["explicit", "loaded"])
async def test_lifespan_uses_selected_settings(
    explicit_settings: bool,
    api_settings: ApiSettings,
    database_resources: tuple[Database, AsyncMock],
    database_factory: Mock,
    settings_loader: Mock,
) -> None:
    database, _ = database_resources
    application = main.create_app(api_settings if explicit_settings else None)

    async with application.router.lifespan_context(application):
        assert application.state.settings is api_settings
        assert application.state.database is database
        database_factory.assert_called_once_with(api_settings)
        if explicit_settings:
            settings_loader.assert_not_called()
        else:
            settings_loader.assert_called_once_with()


@pytest.mark.parametrize("failed", [False, True], ids=["normal-exit", "exception"])
async def test_lifespan_releases_resources_and_clears_state(
    failed: bool, api_settings: ApiSettings, database_resources: tuple[Database, AsyncMock]
) -> None:
    _, engine_dispose = database_resources
    application = main.create_app(api_settings)

    async def run_lifespan() -> None:
        async with application.router.lifespan_context(application):
            engine_dispose.assert_not_awaited()
            if failed:
                raise RuntimeError("Synthetic lifespan failure")

    if failed:
        with pytest.raises(RuntimeError, match="Synthetic lifespan failure"):
            await run_lifespan()
    else:
        await run_lifespan()

    engine_dispose.assert_awaited_once_with()
    assert not hasattr(application.state, "database")
    assert not hasattr(application.state, "settings")


async def test_applications_own_independent_resources(
    api_settings: ApiSettings,
    database_resources: tuple[Database, AsyncMock],
    database_factory: Mock,
) -> None:
    database, engine_dispose = database_resources
    other_settings = api_settings.model_copy(update={"postgres_db": "other_synthetic_database"})
    other_database, other_dispose = _new_database()
    database_factory.side_effect = [database, other_database]
    first = main.create_app(api_settings)
    second = main.create_app(other_settings)

    async with first.router.lifespan_context(first):
        async with second.router.lifespan_context(second):
            assert first.state.database is database
            assert second.state.database is other_database
            assert first.state.settings is api_settings
            assert second.state.settings is other_settings
        other_dispose.assert_awaited_once_with()
        engine_dispose.assert_not_awaited()
        assert first.state.database is database
        assert not hasattr(second.state, "database")

    engine_dispose.assert_awaited_once_with()
