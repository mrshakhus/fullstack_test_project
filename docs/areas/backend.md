# Инфраструктура backend

## Назначение

FastAPI обслуживает встроенную документацию `/docs` и JSON-схему `/openapi.json`.
В шаблоне нет прикладных HTTP-операций, ORM-моделей или миграций приложения.

## Расположение (Location)

- [Локальные инструкции и команды backend](../../backend/AGENTS.md).
- [Фабрика приложения](../../backend/app/main.py), [настройки](../../backend/app/config/base.py).
- [Base и mixins](../../backend/app/db/base.py), [ресурсы БД](../../backend/app/db/session.py),
  [транзакции](../../backend/app/db/transactions.py).
- [Alembic](../../backend/app/alembic/), [Compose приложения](../../backend/docker-compose.yml),
  [отдельный Compose для тестов](../../backend/compose.test.yml).

## Контракты и инварианты

### API и настройки

- `create_app(settings)` принимает полную явную конфигурацию. Без неё чтение `.env`
  отложено до lifespan; переменные процесса имеют приоритет. Engine и фабрика сессий
  принадлежат конкретному приложению; engine освобождается при завершении lifespan.
- При добавлении API разместите модули в `app/api/<feature>/` и подключите их роутеры
  в `create_app`. Границы router, schemas и service заданы в [backend/AGENTS.md](../../backend/AGENTS.md#архитектурные-инварианты).

### Сессии, транзакции и миграции

- `get_async_session` выдаёт отдельную AsyncSession из ресурсов приложения.
  `@transactional` с `commit=True` фиксирует транзакцию после успешной операции и откатывает её
  при ошибке; с `commit=False` выполняет flush и оставляет commit/rollback вызывающему коду.
- Добавляйте модели на общем `Base` и импортируйте их из `app/db/models/__init__.py`,
  чтобы Alembic видел их в metadata. Для новой схемы добавьте revision по
  [правилам БД](../../.agents/rules/backend/database.md).
- Без прикладных revision `upgrade head` на новой БД подготавливает только пустую
  служебную таблицу `alembic_version`. Шаблон не предназначен для обновления чужой схемы.
- Compose использует отдельный именованный том. Запуск приложения через Compose включает
  migrator; `docker compose down` без `-v` сохраняет том.

### Отдельная тестовая PostgreSQL

- Интеграционный набор проверяет запрос через AsyncSession на отдельной PostgreSQL 16.
  До и после набора сверяются имя БД и роль, таблицы `public`, Alembic heads и отсутствие строк
  в прикладных таблицах. В чистом шаблоне heads пусты; набор не пишет данные и не очищает
  таблицы. Для будущих тестов с записью добавляйте явную очистку только созданных ими данных.
- Unit-тесты не используют PostgreSQL или рабочий `.env`. Они проверяют в том числе
  lifespan, конфигурацию, транзакционный декоратор и встроенную документацию API.

#### Подготовка и жизненный цикл

Из `backend/` с установленными зависимостями и отдельным `.env.test` по образцу
`.env.test.example`:

```bash
uv run --no-sync pytest tests/unit
uv run --no-sync python -m scripts.run_tests
uv run --no-sync python -m scripts.run_tests integration tests/integration/test_database.py
```

Первый вызов не требует Docker. Раннер требует локальный Unix-сокет Docker и свободный
loopback-порт (5002 по образцу). Он создаёт Compose-проект с уникальным именем и PostgreSQL
на `tmpfs`, применяет миграции к тестовой БД, дважды запускает integration в отдельных
процессах и убирает свой Compose-проект. Тестовые пароли не должны совпадать с рабочими.

## Сигналы обновления (BreakageSignals)

- Изменились маршруты, env-контракт, lifecycle приложения, схема или Compose.
- Добавились ORM-модели, ревизии либо тесты с записью данных.
- Изменились локальные инструкции backend, маршрутизация стандартов или команды проверок.
