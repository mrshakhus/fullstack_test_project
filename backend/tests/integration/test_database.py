from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession


async def test_session_can_query_prepared_postgresql(db_session: AsyncSession) -> None:
    assert await db_session.scalar(select(1)) == 1
