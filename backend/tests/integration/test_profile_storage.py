from datetime import date
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.profile.service import InterestCode
from app.db.models import Profile


async def test_two_guest_profiles_persist_independently(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    birth_date = date(2000, 6, 15)
    interests = [InterestCode.SCIENCE, InterestCode.CULTURE]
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
