from collections.abc import AsyncIterator
from datetime import date
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import delete, insert, null
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Profile
from app.news_topics import NewsTopic


@pytest_asyncio.fixture
async def tracked_profile_ids(
    session_factory: async_sessionmaker[AsyncSession],
) -> AsyncIterator[tuple[UUID, UUID]]:
    """Удаляет только строки этого теста, даже если проверяемое ограничение не сработало."""
    ids = uuid4(), uuid4()
    try:
        yield ids
    finally:
        async with session_factory.begin() as cleanup:
            await cleanup.execute(delete(Profile).where(Profile.id.in_(ids)))


def _postgres_error(error: IntegrityError) -> BaseException:
    # SQLAlchemy оборачивает ошибку asyncpg, а данные PostgreSQL остаются в причине.
    original = error.orig
    assert isinstance(original, BaseException)
    cause = original.__cause__
    assert cause is not None
    return cause


async def test_two_guest_profiles_persist_independently(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    birth_date = date(2000, 6, 15)
    interests = [NewsTopic.SPACE_AND_ASTRONOMY, NewsTopic.HISTORY_AND_ARCHAEOLOGY]
    first = Profile(birth_date=birth_date, interests=interests)
    second = Profile(birth_date=birth_date, interests=[])
    created_ids: tuple[UUID, ...] = ()

    try:
        async with session_factory.begin() as writer:
            writer.add_all([first, second])
            await writer.flush()
            created_ids = (first.id, second.id)

        assert first.id != second.id
        async with session_factory() as reader:
            saved_first = await reader.get(Profile, first.id)
            saved_second = await reader.get(Profile, second.id)
            assert saved_first is not None
            assert saved_second is not None
            assert saved_first.birth_date == birth_date
            assert saved_second.birth_date == birth_date
            assert saved_first.interests == interests
            assert saved_second.interests == []
    finally:
        if created_ids:
            async with session_factory.begin() as cleanup:
                await cleanup.execute(delete(Profile).where(Profile.id.in_(created_ids)))


async def test_duplicate_profile_id_rolls_back_insert_and_preserves_existing_profile(
    session_factory: async_sessionmaker[AsyncSession], tracked_profile_ids: tuple[UUID, UUID]
) -> None:
    existing_id, pending_id = tracked_profile_ids
    birth_date = date(2000, 6, 15)
    interests = [NewsTopic.SPACE_AND_ASTRONOMY]
    async with session_factory.begin() as writer:
        writer.add(Profile(id=existing_id, birth_date=birth_date, interests=interests))

    with pytest.raises(IntegrityError) as error:
        async with session_factory.begin() as writer:
            writer.add(Profile(id=pending_id, birth_date=birth_date, interests=[]))
            await writer.flush()
            await writer.execute(
                insert(Profile).values(
                    id=existing_id,
                    birth_date=date(2001, 6, 15),
                    interests=[NewsTopic.HISTORY_AND_ARCHAEOLOGY],
                )
            )

    violation = _postgres_error(error.value)
    assert getattr(violation, "sqlstate", None) == "23505"
    assert getattr(violation, "constraint_name", None) == "profiles_pkey"
    async with session_factory() as reader:
        saved = await reader.get(Profile, existing_id)
        assert saved is not None
        assert saved.birth_date == birth_date
        assert saved.interests == interests
        assert await reader.get(Profile, pending_id) is None


@pytest.mark.parametrize("column", ["birth_date", "interests"])
async def test_null_profile_field_rolls_back_all_inserts(
    session_factory: async_sessionmaker[AsyncSession],
    tracked_profile_ids: tuple[UUID, UUID],
    column: str,
) -> None:
    pending_id, invalid_id = tracked_profile_ids
    birth_date = date(2000, 6, 15)
    invalid_insert = insert(Profile).values(id=invalid_id, birth_date=birth_date, interests=[])

    with pytest.raises(IntegrityError) as error:
        async with session_factory.begin() as writer:
            writer.add(Profile(id=pending_id, birth_date=birth_date, interests=[]))
            await writer.flush()
            await writer.execute(invalid_insert.values({column: null()}))

    violation = _postgres_error(error.value)
    assert getattr(violation, "sqlstate", None) == "23502"
    assert getattr(violation, "column_name", None) == column
    async with session_factory() as reader:
        assert await reader.get(Profile, pending_id) is None
        assert await reader.get(Profile, invalid_id) is None
