from collections.abc import Awaitable, Callable
from inspect import Parameter, signature
from typing import NamedTuple
from unittest.mock import AsyncMock, create_autospec

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.transactions import transactional


class MockedSession(NamedTuple):
    session: AsyncSession
    commit: AsyncMock
    flush: AsyncMock
    rollback: AsyncMock


class WriteService:
    def __init__(self, session: AsyncSession, failure: ValueError | None = None) -> None:
        self.session = session
        self.failure = failure
        self.values: list[int] = []

    @transactional
    async def write(self, value: int, *, commit: bool) -> int:
        """Возвращает значение после условной бизнес-операции."""
        self.values.append(value)
        if self.failure is not None:
            raise self.failure
        return value

    @transactional
    async def write_nested(self, value: int, *, commit: bool) -> int:
        return await self.write(value, commit=False)


@pytest.fixture
def mocked_session() -> MockedSession:
    session = create_autospec(AsyncSession, instance=True, spec_set=True)
    return MockedSession(session, session.commit, session.flush, session.rollback)


@pytest.mark.parametrize("commit", [False, True])
async def test_success_finalizes_before_returning_result(
    mocked_session: MockedSession, commit: bool
) -> None:
    service = WriteService(mocked_session.session)

    result = await service.write(7, commit=commit)

    assert result == 7
    assert service.values == [7]
    if commit:
        mocked_session.commit.assert_awaited_once_with()
        mocked_session.flush.assert_not_awaited()
    else:
        mocked_session.flush.assert_awaited_once_with()
        mocked_session.commit.assert_not_awaited()
    mocked_session.rollback.assert_not_awaited()


@pytest.mark.parametrize("commit", [False, True])
async def test_business_error_is_preserved_and_only_owner_rolls_back(
    mocked_session: MockedSession, commit: bool
) -> None:
    failure = ValueError("Synthetic business failure")
    service = WriteService(mocked_session.session, failure=failure)

    with pytest.raises(ValueError, match="Synthetic business failure") as caught:
        await service.write(7, commit=commit)

    assert caught.value is failure
    assert service.values == [7]
    mocked_session.commit.assert_not_awaited()
    mocked_session.flush.assert_not_awaited()
    if commit:
        mocked_session.rollback.assert_awaited_once_with()
    else:
        mocked_session.rollback.assert_not_awaited()


@pytest.mark.parametrize("commit", [False, True])
async def test_finalization_error_is_preserved_and_only_owner_rolls_back(
    mocked_session: MockedSession, commit: bool
) -> None:
    failure = RuntimeError("Synthetic finalization failure")
    finalizer = mocked_session.commit if commit else mocked_session.flush
    finalizer.side_effect = failure
    service = WriteService(mocked_session.session)

    with pytest.raises(RuntimeError, match="Synthetic finalization failure") as caught:
        await service.write(7, commit=commit)

    assert caught.value is failure
    assert service.values == [7]
    finalizer.assert_awaited_once_with()
    if commit:
        mocked_session.flush.assert_not_awaited()
        mocked_session.rollback.assert_awaited_once_with()
    else:
        mocked_session.commit.assert_not_awaited()
        mocked_session.rollback.assert_not_awaited()


def test_decorator_preserves_bound_signature_and_metadata(mocked_session: MockedSession) -> None:
    method = WriteService(mocked_session.session).write
    method_signature = signature(method)

    assert list(method_signature.parameters) == ["value", "commit"]
    assert method_signature.parameters["value"].annotation is int
    assert method_signature.parameters["commit"].annotation is bool
    assert method_signature.parameters["commit"].kind is Parameter.KEYWORD_ONLY
    assert method_signature.parameters["commit"].default is Parameter.empty
    assert method_signature.return_annotation is int
    assert method.__name__ == "write"
    assert method.__doc__ == "Возвращает значение после условной бизнес-операции."


def test_decorator_rejects_method_without_commit() -> None:
    async def operation(self: WriteService, value: int) -> int:
        return value

    with pytest.raises(TypeError, match="keyword-only 'commit' without a default"):
        transactional(operation)


def test_decorator_rejects_positional_commit_parameter() -> None:
    async def operation(self: WriteService, value: int, commit: bool) -> int:
        return value

    with pytest.raises(TypeError, match="keyword-only 'commit' without a default"):
        transactional(operation)


def test_decorator_rejects_commit_default() -> None:
    async def operation(self: WriteService, value: int, *, commit: bool = True) -> int:
        return value

    with pytest.raises(TypeError, match="keyword-only 'commit' without a default"):
        transactional(operation)


@pytest.mark.parametrize("commit", [None, 1, "false"])
async def test_invalid_runtime_flag_does_not_execute_method_or_touch_session(
    mocked_session: MockedSession, commit: object
) -> None:
    service = WriteService(mocked_session.session)
    # Имитируем динамического вызывающего без известной сигнатуры. Обычные вызовы выше
    # сохраняют точные типы; здесь намеренно проверяется защита от неверного runtime-ввода.
    dynamic_call: Callable[..., Awaitable[int]] = service.write

    with pytest.raises(TypeError, match="commit must be explicitly provided as bool"):
        await dynamic_call(7, commit=commit)

    assert service.values == []
    mocked_session.commit.assert_not_awaited()
    mocked_session.flush.assert_not_awaited()
    mocked_session.rollback.assert_not_awaited()


@pytest.mark.parametrize("positional", [False, True], ids=["missing", "positional"])
async def test_invalid_call_shape_is_rejected_before_business_logic(
    mocked_session: MockedSession, positional: bool
) -> None:
    service = WriteService(mocked_session.session)
    dynamic_call: Callable[..., Awaitable[int]] = service.write
    message = (
        "too many positional arguments"
        if positional
        else "missing a required keyword-only argument: 'commit'"
    )

    with pytest.raises(TypeError, match=message):
        if positional:
            await dynamic_call(7, True)
        else:
            await dynamic_call(7)

    assert service.values == []
    mocked_session.commit.assert_not_awaited()
    mocked_session.flush.assert_not_awaited()
    mocked_session.rollback.assert_not_awaited()


async def test_nested_write_flushes_but_only_outer_write_commits(
    mocked_session: MockedSession,
) -> None:
    service = WriteService(mocked_session.session)

    assert await service.write_nested(7, commit=True) == 7

    assert service.values == [7]
    mocked_session.flush.assert_awaited_once_with()
    mocked_session.commit.assert_awaited_once_with()
    mocked_session.rollback.assert_not_awaited()


async def test_nested_failure_is_rolled_back_once_by_outer_owner(
    mocked_session: MockedSession,
) -> None:
    failure = ValueError("Synthetic nested failure")
    service = WriteService(mocked_session.session, failure=failure)

    with pytest.raises(ValueError, match="Synthetic nested failure") as caught:
        await service.write_nested(7, commit=True)

    assert caught.value is failure
    mocked_session.rollback.assert_awaited_once_with()
    mocked_session.commit.assert_not_awaited()
    mocked_session.flush.assert_not_awaited()
