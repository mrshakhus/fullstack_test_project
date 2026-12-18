# Backend — инструкции агенту

## Область и общие ограничения
- Применяется к `backend/`: Python-коду, API, БД, тестам, зависимостям и конфигурации.
- Прочитай [корневые инструкции](../AGENTS.md) и [общий регламент](../.agents/AGENTS.md).
  Полномочия на Git, секреты, Docker, подключения и миграции определяет только корень;
  локальные команды и skills их не расширяют.
- Изменение API-контракта оценивай и со стороны клиента. Если задача затрагивает frontend,
  прочитай его локальные инструкции, когда они появятся; не меняй клиент вне области задачи.

## Архитектурные инварианты
- Python `>=3.12,<3.13`, менеджер `uv`, зависимости в `backend/pyproject.toml`
  и `backend/uv.lock`.
- API: `backend/app/api/<feature>/{router.py,schemas.py,service.py}`;
  HTTP-контракт — router/schemas, бизнес-операции — service.
- Router не выполняет SQL-запросы и не управляет транзакциями; AsyncSession можно
  получить через Depends и передать в service.
- Service не использует FastAPI Request, Response и HTTPException:
  бизнес-ошибки преобразуются в HTTP-ответ на транспортной границе.
- SQLAlchemy 2: модели в `backend/app/db/models/`, Base/mixins в `db/base.py`,
  engine и async-сессии в `db/session.py`; не вводи репозитории без реальной необходимости.
- Используй импорты `app.…`; рабочая директория Python-команд — `backend/`.
- Alembic остаётся в `backend/app/alembic/`, конфигурация — `backend/app/alembic.ini`.
- Изменение моделей, влияющее на схему БД, сопровождается Alembic revision;
  подробности — в [стандарте БД](../.agents/rules/backend/database.md).
- В моделях сохраняй комментарий перед каждым полем и docstring назначения класса.

## Выбор стандартов и skills
- При изменении Python-кода, зависимостей или инструментов читай
  [Python-стандарт](../.agents/rules/backend/python-standards.md).
- При работе с HTTP-ответами, OpenAPI и параметрами или зависимостями FastAPI читай
  [стандарт HTTP-контракта](../.agents/rules/backend/api-contract.md).
- При работе с SQLAlchemy, запросами, транзакциями или Alembic читай
  [стандарт БД](../.agents/rules/backend/database.md).
- При изменении поведения, написании тестов или оценке покрытия читай
  [стандарт тестирования](../.agents/rules/backend/testing.md).
- При работе с секретами, внешними данными, экспортами или рискованными командами читай
  [безопасность](../.agents/rules/security.md); при изменении документации —
  [стандарт документации](../.agents/rules/docs.md). Не читай все стандарты без причины.
- Выбирай процедуру по задаче: `fastapi-feature` — новая API-функция,
  `backend-bugfix` — дефект backend, `backend-tests-unit` — изолированные Python-тесты,
  `backend-tests-integration` — API/хранение с реальной PostgreSQL,
  `database-migration` — подготовка revision и проверка на временной БД без применения к целевой БД.
- `small-fix`, `code-review` и `investigate-codebase` — общие процедуры;
  в backend-области они используют локальные инварианты и релевантные стандарты выше.

## Проверки backend
- Обязательность определяет [корневой DoD](../AGENTS.md#definition-of-done).
  Команды ниже выполняй из `backend/` в уже установленном окружении. Для статических
  проверок успех — код `0`; они не запускают приложение и не применяют миграции:
  ```bash
  uv run --no-sync ruff check .
  uv run --no-sync ruff format --check .
  timeout 30s uv run --no-sync basedpyright
  uv run --no-sync bandit -c pyproject.toml -r app
  ```
- Unit-тесты запускай напрямую, без Docker:
  ```bash
  uv run --no-sync pytest tests/unit
  ```
  Успех — код `0` и фактически выполненные тесты; pytest exit `5` означает отсутствие
  тестов, а не успешное тестирование. Целевой набор дополняет обязательные проверки задачи.
- Способ интеграционного прогона выбирай по
  [стандарту тестирования](../.agents/rules/backend/testing.md#integration-и-покрытие),
  команды раннера и предпосылки — в [карточке backend](../docs/areas/backend.md#подготовка-и-жизненный-цикл).
  Полномочия и узкие исключения для миграций и тестового раннера — только в
  [корневых правилах безопасности](../AGENTS.md#безопасность-и-данные).
- `--no-sync` исключает неявную установку пакетов. Если `uv` не в PATH, используй
  установленный `~/.local/bin/uv`; отсутствие инструментов — блокер, не повод устанавливать их молча.
- `--ignore=data` задан в `addopts` файла `backend/pyproject.toml` и исключает файлы
  PostgreSQL из поиска тестов.
- Для правки только Markdown достаточно проверки ссылок, фактов и команд:
  backend, Docker и БД ради проверки текста не запускай.
