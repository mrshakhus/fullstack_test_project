"""Завершение записывающих операций DB-сервисов без создания новых сессий."""

from collections.abc import Awaitable, Callable
from functools import wraps
from inspect import Parameter, signature
from typing import Concatenate, Protocol

from sqlalchemy.ext.asyncio import AsyncSession


class HasSession(Protocol):
    """Структурный контракт: сервис предоставляет уже созданную async-сессию."""

    # Наследовать сервисы от этого Protocol не нужно: достаточно атрибута нужного типа.
    # Это ограничение для статического анализатора, а не новый базовый класс сервисов.
    session: AsyncSession


def transactional[S: HasSession, R, **P](
    method: Callable[Concatenate[S, P], Awaitable[R]],
) -> Callable[Concatenate[S, P], Awaitable[R]]:
    """Оборачивает метод с обязательным keyword-only параметром ``commit``.

    При commit=True фиксирует всю текущую транзакцию после успешного метода и откатывает
    её при исключении Exception из метода или commit. При commit=False только выполняет
    flush; завершение транзакции, в том числе после ошибки, остаётся вызывающему коду.

    Декоратор не создаёт/закрывает сессию и не открывает session.begin(). Верхняя операция
    передаёт commit=True, вложенные операции на той же сессии — commit=False. Внутри
    декорируемого метода не должно быть собственных commit/rollback. Если сгенерированный
    ID нужен ещё во время работы метода, он может самостоятельно вызвать flush.

    Raises:
        TypeError: У метода нет обязательного keyword-only commit либо при вызове
            передано не bool или нарушена исходная сигнатура.
    """
    # S сохраняет конкретный тип self, P — остальные параметры (включая их имена,
    # обязательность и keyword-only ограничения), R — результат после await.
    # Concatenate явно добавляет self перед P. Возвращаемый Callable имеет тот же
    # контракт: типизатор не должен превратить create(data, *, commit: bool) в вызов
    # с произвольными аргументами и неизвестным результатом.

    # Сигнатуру читаем один раз при применении @transactional, не при каждом запросе.
    # ParamSpec сохраняет существующую сигнатуру, но сам не требует параметр commit.
    # Поэтому форму этого параметра проверяем отдельно до первого вызова сервиса.

    method_signature = signature(method)
    commit_parameter = method_signature.parameters.get("commit")
    if (
        commit_parameter is None
        or commit_parameter.kind != Parameter.KEYWORD_ONLY
        or commit_parameter.default is not Parameter.empty
    ):
        raise TypeError("Transactional methods require keyword-only 'commit' without a default.")

    # wraps сохраняет имя/docstring и __wrapped__ для inspect.signature и инструментов.
    # Он не заменяет типизацию через S/P/R: introspection и статический анализ — разные задачи.
    @wraps(method)
    async def wrapper(self: S, /, *args: P.args, **kwargs: P.kwargs) -> R:
        # / делает self позиционным, как первый параметр в Concatenate. Остальные
        # аргументы передаём без изменений, чтобы исходный метод по-прежнему получил commit.
        # bind сопоставляет значения именам и проверяет форму вызова, не выполняя метод.
        arguments = method_signature.bind(self, *args, **kwargs)
        commit = arguments.arguments.get("commit")

        # Аннотация bool не проверяет значение во время выполнения. Проверка нужна,
        # чтобы, например, строка "false" не стала разрешением на commit как truthy-значение.
        if not isinstance(commit, bool):
            raise TypeError("commit must be explicitly provided as bool")

        try:
            # Сначала выполняем всю бизнес-логику. Даже ошибка раннего SELECT попадёт
            # в общий обработчик, в отличие от helper-функции только в конце метода.
            result = await method(self, *args, **kwargs)
            if commit:
                # commit сам выполняет flush. Успешный результат возвращаем только
                # после фиксации; commit затрагивает все изменения текущей транзакции.
                await self.session.commit()
            else:
                # Flush отправляет SQL и заполняет defaults, но не фиксирует изменения:
                # внешний владелец ещё может сохранить или откатить всю операцию.
                await self.session.flush()
        except Exception:
            # Широкий перехват здесь только для cleanup, не для подмены бизнес-ошибок.
            # Вложенный вызов не откатывает чужую транзакцию; исходная ошибка идёт выше.
            if commit:
                await self.session.rollback()
            raise

        # Отмена async-задачи не поглощается через except Exception. Закрытие сессии
        # при отмене остаётся её владельцу (для HTTP — async context manager dependency).
        return result

    return wrapper
