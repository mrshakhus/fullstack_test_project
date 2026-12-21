# Документация шаблона

Маршрут чтения: **индекс → нужная карточка → исходники и тесты**.

| Область | Основные пути | Карточка |
|---|---|---|
| Backend, миграции и тестовая среда | `backend/app/`, `backend/tests/`, `backend/scripts/` | [Инфраструктура backend](areas/backend.md) |
| Гостевая сессия и профиль | `backend/app/api/guest_session/`, `backend/app/api/profile/`, `backend/app/db/models/profile.py` | [Гостевая сессия и профиль](areas/backend.md#профиль-пользователя-план-реализации) |
| Календарь и привычки | `backend/app/api/habits/`, `backend/app/db/models/habit.py` | [Контракт привычек](areas/backend.md#календарь-и-привычки) |
| Новости из RSS | `backend/app/api/news/`, `backend/app/news_worker.py`, `backend/app/db/models/news_article.py` | [Контракт и хранение новостей](areas/backend.md#новости-из-rss) |
| Плитка «Новости» | `frontend/src/features/news/`, `frontend/src/features/news-admin/`, `frontend/src/shared/api/news.ts`, `frontend/tests/browser/news.spec.ts` | [Решения по лентам и подборке](decisions.md#общий-реестр-лент-новостей) |
| Кабинет DaySpace | `frontend/src/pages/dashboard/`, `frontend/src/features/`, `frontend/src/shared/api/` | [Гостевая сессия и выбранный день](decisions.md#одна-гостевая-сессия-и-один-выбранный-день-в-кабинете) |
| Установка дня и гороскоп | `frontend/src/features/daily/`, `frontend/tests/browser/daily.spec.ts` | [Развлекательные тексты для выбранного дня](decisions.md#развлекательные-тексты-для-выбранного-дня) |
| Кубик | `frontend/src/features/dice/`, `frontend/tests/browser/dice.spec.ts` | [Виртуальный кубик](decisions.md#виртуальный-кубик) |
| Таро и раскладка игр | `frontend/src/features/tarot/`, `frontend/src/pages/dashboard/`, `frontend/tests/browser/tarot.spec.ts` | [Таро и ряд игр](decisions.md#таро-и-ряд-игр) |
| Каркас frontend | `frontend/src/`, `frontend/Dockerfile`, `frontend/vite.config.ts`, `backend/docker-compose.yml` | [Сборка и раздача frontend](decisions.md#сборка-и-раздача-frontend) |
| Типы frontend из OpenAPI | `frontend/scripts/generate-api-types.mjs`, `frontend/src/shared/api/generated/` | [Генерация типов API](../frontend/AGENTS.md#генерация-типов-api) |
| Браузерные проверки frontend: заглушки и E2E | `frontend/scripts/run_playwright.py`, `frontend/Dockerfile.playwright`, `backend/compose.playwright.yml` | [Браузерные тесты](../frontend/AGENTS.md#браузерные-тесты) |
| Проверки CLI раннера Playwright | `frontend/tests/runner/` | [Тесты раннера Playwright](../frontend/AGENTS.md#тесты-раннера-playwright) |

- [Быстрый старт и ручная проверка](../README.md).
- [Архитектурные решения](decisions.md).
- [История работы с AI](ai-sessions/README.md) — материал для сдачи, не часть маршрута чтения агента.
- [Инструкции проекта](../AGENTS.md) и [рабочий процесс](../.agents/AGENTS.md).
- [Инструкции backend](../backend/AGENTS.md): локальная архитектура, стандарты и команды проверок.
- [Инструкции frontend](../frontend/AGENTS.md): локальная архитектура и команды проверок.
