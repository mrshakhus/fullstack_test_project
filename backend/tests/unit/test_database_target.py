from unittest.mock import Mock, create_autospec

import pytest
from sqlalchemy.ext.asyncio import AsyncConnection

from app.config.base import Settings
from tests.utils.database import DatabaseTargetError, verify_database_target


@pytest.fixture
def query_result(synthetic_settings: Settings) -> Mock:
    result = Mock(spec_set=["one"])
    result.one.return_value = (synthetic_settings.postgres_db, synthetic_settings.postgres_user)
    return result


@pytest.fixture
def connection(query_result: Mock) -> AsyncConnection:
    mock_connection = create_autospec(AsyncConnection, instance=True, spec_set=True)
    mock_connection.execute.return_value = query_result
    return mock_connection


async def test_accepts_matching_database_and_role(
    connection: AsyncConnection, synthetic_settings: Settings
) -> None:
    assert await verify_database_target(connection, synthetic_settings) is None


@pytest.mark.parametrize("mismatch", ["database", "role"])
async def test_rejects_independently_mismatched_database_or_role(
    mismatch: str, connection: AsyncConnection, query_result: Mock, synthetic_settings: Settings
) -> None:
    query_result.one.return_value = (
        "other_database" if mismatch == "database" else synthetic_settings.postgres_db,
        "other_role" if mismatch == "role" else synthetic_settings.postgres_user,
    )

    with pytest.raises(DatabaseTargetError, match="database or user does not match"):
        await verify_database_target(connection, synthetic_settings)
