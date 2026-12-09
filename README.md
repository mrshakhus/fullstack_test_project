# Шаблон проекта

Стартовый проект на Python 3.12: FastAPI, PostgreSQL 16, SQLAlchemy и Alembic.
Предметной логики и прикладных таблиц нет.

## Локальный запуск

В новом экземпляре проекта, из каталога `backend/`:

1. Создайте `.env` на основе `.env.example`. Задайте `POSTGRES_USER`, `POSTGRES_PASSWORD`
   и `POSTGRES_DB` для новой БД. Для Compose оставьте `POSTGRES_HOST=postgres_db`.
2. Запустите `docker compose up --build`. Compose создаст том PostgreSQL и запустит
   Alembic перед запуском API. Не подключайте к шаблону БД другого проекта.
3. Откройте [Swagger UI](http://127.0.0.1:8001/docs).

## Тесты

Из `backend/` установите окружение командой `uv sync --locked`, затем выполните:

```bash
uv run --no-sync pytest tests/unit
```

Для полного прогона нужен локальный Docker Compose. Создайте `.env.test` из
`.env.test.example` с двумя разными тестовыми паролями и выполните
`uv run --no-sync python -m scripts.run_tests`. Раннер поднимает и удаляет отдельную
временную PostgreSQL.

Точки расширения приложения и подробности тестовой среды — в [документации](docs/INDEX.md).
