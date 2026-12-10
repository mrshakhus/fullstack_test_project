# Документация шаблона

Маршрут чтения: **индекс → нужная карточка → исходники и тесты**.

| Область | Основные пути | Карточка |
|---|---|---|
| Backend, миграции и тестовая среда | `backend/app/`, `backend/tests/`, `backend/scripts/` | [Инфраструктура backend](areas/backend.md) |
| Гостевая сессия и профиль | `backend/app/api/guest_session/`, `backend/app/api/profile/`, `backend/app/db/models/profile.py` | [Гостевая сессия и профиль](areas/backend.md#профиль-пользователя-план-реализации) |
| Каркас frontend | `frontend/src/`, `frontend/Dockerfile`, `frontend/vite.config.ts`, `backend/docker-compose.yml` | [Запуск frontend](../README.md#запуск-frontend) |
| Типы frontend из OpenAPI | `frontend/scripts/generate-api-types.mjs`, `frontend/src/shared/api/generated/` | [Генерация типов API](../frontend/AGENTS.md#генерация-типов-api) |
| Браузерные проверки frontend | `frontend/playwright.config.ts`, `frontend/vite.browser.config.ts` | [Браузерные тесты](../frontend/AGENTS.md#браузерные-тесты) |

- [Локальный запуск и тесты](../README.md).
- [Архитектурные решения](decisions.md).
- [История работы с AI](ai-sessions/README.md) — материал для сдачи, не часть маршрута чтения агента.
- [Инструкции проекта](../AGENTS.md) и [рабочий процесс](../.agents/AGENTS.md).
- [Инструкции backend](../backend/AGENTS.md): локальная архитектура, стандарты и команды проверок.
- [Инструкции frontend](../frontend/AGENTS.md): локальная архитектура и команды проверок.
