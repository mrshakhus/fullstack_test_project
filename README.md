# Шаблон проекта

Backend на Python 3.12: FastAPI, PostgreSQL 16, SQLAlchemy и Alembic.
В DaySpace можно создать и редактировать гостевой профиль с датой рождения и интересами.

## Запуск backend

В новом экземпляре проекта, из каталога `backend/`:

1. Создайте `.env` на основе `.env.example`. Задайте `POSTGRES_USER`, `POSTGRES_PASSWORD`
   и `POSTGRES_DB` для новой БД. Для Compose оставьте `POSTGRES_HOST=postgres_db`.
   Задайте `GUEST_SESSION_SECRET`: отдельный случайный ключ минимум из 32 символов
   (например, сгенерируйте командой `openssl rand -hex 32`). Не коммитьте ключ.
   `GUEST_SESSION_SECURE=false` подходит только для локального HTTP; на HTTPS оставьте `true`.
2. Запустите `docker compose up --build`. Compose запустит Vite, PostgreSQL и FastAPI.
   Перед запуском API он применит существующие миграции Alembic. Не подключайте БД другого проекта.
3. Откройте [Swagger UI](http://127.0.0.1:8031/docs). Сначала вызовите
   `POST /api/guest-session`, затем `GET` или `PUT /api/profile` в том же браузере.
   [Контракт и ограничения гостевой сессии](docs/areas/backend.md#профиль-пользователя-план-реализации).

## Запуск frontend

**В Docker:** после настройки backend по шагам выше выполните `docker compose up --build`
из `backend/` и откройте [http://localhost:5173](http://localhost:5173). Node.js на хосте не нужен.
Vite обновляет страницу при сохранении исходников и проксирует `/api` на `http://api:8000`
по умолчанию. В режиме разработки Vite отправляет сигнал поддержания WebSocket каждые 5 секунд,
чтобы соединение автообновления не простаивало при пробросе порта из WSL. Если есть
`frontend/.env`, Compose передаёт его в контейнер фронта. Для FastAPI
в той же сети Compose оставьте в этом файле `API_PROXY_TARGET=http://api:8000`.
При изменении зависимостей или конфигурации сборки повторите запуск с `--build`. Чтобы только
собрать образ фронта, выполните `docker compose build frontend` из `backend/` — сервисы
и миграции не запустятся.

**Напрямую в WSL:** нужен Node.js 24 с npm. Из `frontend/`:

```bash
npm ci
npm run dev
```

Откройте адрес из терминала (обычно `http://localhost:5173`). Vite обновляет страницу при изменении кода.
Запросы к `/api` Vite перенаправляет на `http://127.0.0.1:8031`, сохраняя исходный `Host` для
проверки `Origin` в FastAPI. Если API запущен по другому адресу, скопируйте
[`frontend/.env.example`](frontend/.env.example) в `frontend/.env` и измените `API_PROXY_TARGET`.
Для работы профиля нужен запущенный API. Заполните форму и нажмите «Сохранить профиль»:
возраст и знак зодиака рассчитает сервер. После перезагрузки доступны те же данные, пока
браузер сохраняет действующую гостевую cookie.
Команды проверки перечислены в [frontend/AGENTS.md](frontend/AGENTS.md#проверки-frontend).
После изменения API [обновите сгенерированные типы](frontend/AGENTS.md#генерация-типов-api).

## Тесты

Из корня репозитория с Python 3.11+ и локальным Docker:

```bash
python3 frontend/scripts/run_playwright.py browser  # С заглушкой API, без внешней сети
python3 frontend/scripts/run_playwright.py e2e      # С реальным FastAPI и временной PostgreSQL
```

Обе команды используют один образ с Chromium. Тест с заглушкой проверяет, что после ошибки
сохранения введённые данные не пропадают. E2E проверяет создание и редактирование профиля
с перезагрузкой страницы. Он применяет миграции к новой временной БД и не подключается
к рабочей или уже запущенной тестовой БД. Подробнее — [браузерные тесты](frontend/AGENTS.md#браузерные-тесты).
[Тесты самого раннера](frontend/AGENTS.md#тесты-раннера-playwright) запускаются отдельно через
pytest, без Docker.

Из `backend/` установите окружение командой `uv sync --locked`, затем выполните:

```bash
uv run --no-sync pytest tests/unit
```

Для полного прогона нужен локальный Docker Compose. Создайте `.env.test` из
`.env.test.example` с двумя разными тестовыми паролями и выполните
`uv run --no-sync python -m scripts.run_tests`. Раннер поднимает и удаляет отдельную
временную PostgreSQL.

Точки расширения приложения и подробности тестовой среды — в [документации](docs/INDEX.md).
