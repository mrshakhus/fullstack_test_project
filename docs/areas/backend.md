# Инфраструктура backend

## Назначение

FastAPI обслуживает гостевые сессии, профили, привычки и новости, встроенную документацию
`/docs` и JSON-схему `/openapi.json`.

## Расположение (Location)

- [Локальные инструкции и команды backend](../../backend/AGENTS.md).
- [Фабрика приложения](../../backend/app/main.py), [настройки](../../backend/app/config/base.py).
- [Base и mixins](../../backend/app/db/base.py), [ресурсы БД](../../backend/app/db/session.py),
  [транзакции](../../backend/app/db/transactions.py).
- [Alembic](../../backend/app/alembic/), [Compose приложения](../../backend/docker-compose.yml),
  [отдельный Compose для тестов](../../backend/compose.test.yml),
  [дополнение для браузерных E2E](../../backend/compose.playwright.yml).
- [Роутер гостевых сессий](../../backend/app/api/guest_session/router.py),
   [роутер профиля](../../backend/app/api/profile/router.py),
   [роутер привычек](../../backend/app/api/habits/router.py),
   [роутер новостей](../../backend/app/api/news/router.py) и [реестр RSS](../../backend/app/api/news/feeds.py).
- [Политика кэширования гостевого API](../../backend/app/core/cache_control.py).
- [Конфигурация логирования Uvicorn](../../backend/app/config/logging.json).
- [Фильтр HTTP-логов Uvicorn](../../backend/app/config/access_log.py).

## Контракты и инварианты

### API и настройки

- `create_app(settings)` принимает полную явную конфигурацию. Без неё чтение `.env`
  отложено до lifespan; переменные процесса имеют приоритет. Engine и фабрика сессий
  принадлежат конкретному приложению; engine освобождается при завершении lifespan.
- `ApiSettings` требует `GUEST_SESSION_SECRET` (минимум 32 символа); без него API не запустится.
  Alembic и утилиты БД используют настройки без ключа. `GUEST_SESSION_SECURE` по умолчанию
  включён; отключается только для локального HTTP. Для браузера frontend и API должны
  использовать один origin; прокси должен передавать публичные схему и `Host`, чтобы проверка
  `Origin` видела корректный адрес API. В Compose это делает Vite; см. [сборку и раздачу frontend](../decisions.md#сборка-и-раздача-frontend).
- `CLOUDFLARE_ACCOUNT_ID` и `CLOUDFLARE_API_TOKEN` не нужны для запуска API и `--collect-only`;
  их задают общий базовый `_CloudflareSettings` для `NewsWorkerSettings` (режимы
  `--collect-and-process` и `--process-only`) и `ApiSettings` (только ручка
  `assign-topics`). Пустые значения считаются отсутствующими, токен загружается как `SecretStr`.
  Обычная выдача новостей к Workers AI не обращается. [Как получить токен и Account ID](../../README.md#новости).
- При добавлении API разместите модули в `app/api/<feature>/` и подключите их роутеры
  в `create_app`, где задаётся общий префикс `/api`. В самом роутере задаётся только префикс
  ресурса, например `/habits`. Границы router, schemas и service заданы в
  [backend/AGENTS.md](../../backend/AGENTS.md#архитектурные-инварианты).

### Логирование

Uvicorn применяет [`logging.json`](../../backend/app/config/logging.json) при запуске,
а не при импорте приложения. Модули с `logging.getLogger(__name__)` передают записи родителю
`app`. Он выводит сообщения от `INFO` в `stderr` с временем, уровнем и именем модуля и не
передаёт их выше, чтобы корневой обработчик не дублировал вывод. Ошибки и сообщения запуска
Uvicorn идут в тот же поток. Записи в файл нет. Уровни логов окрашиваются ANSI-кодами в
консольном выводе API и воркера: `DEBUG` — cyan, `INFO` — green, `WARNING` — yellow,
`ERROR` — red, `CRITICAL` — bold red. Если установлена переменная окружения `NO_COLOR`,
цвета отключаются — например, для CI или перенаправления вывода в файл.

Штатный `uvicorn.access` использует отдельный обработчик с фильтром, без middleware.
В строке остаются подсеть клиента (`/24` для IPv4, `/48` для IPv6), метод, путь и статус:
`client_ip=192.0.2.0/24 method=GET path=/api/news status=200`. В вывод попадают только
разрешённые статические пути из `filters.safe_access.paths` в `logging.json`. Остальные,
включая пути с ID, заменяются на `<redacted>`. Порт и query-параметры не выводятся.

Для локальной отладки можно временно добавить в `loggers` запись
`"app.api.news": {"level": "DEBUG"}` — дочерние логгеры новостей будут выводить `DEBUG`,
пока остальные останутся на `INFO`. Не добавляйте отдельный обработчик для этого модуля.

После запуска стека из каталога `backend/` выполните `docker compose logs -f api`, чтобы
посмотреть вывод API. Если API не стартовал из-за сбоя миграций, проверьте `docker compose logs migrator`.

### Сессии, транзакции и миграции

- `get_async_session` выдаёт отдельную AsyncSession из ресурсов приложения.
  `@transactional` с `commit=True` фиксирует транзакцию после успешной операции и откатывает её
  при ошибке; с `commit=False` выполняет flush и оставляет commit/rollback вызывающему коду.
- Добавляйте модели на общем `Base` и импортируйте их из `app/db/models/__init__.py`,
  чтобы Alembic видел их в metadata. Для новой схемы добавьте revision по
  [правилам БД](../../.agents/rules/backend/database.md).
- На новой БД `upgrade head` создаёт служебную таблицу `alembic_version` и прикладные таблицы
  `profiles`, `habits`, `habit_completions`, `news_articles`, `news_article_feeds`,
  `news_feed_statuses`, `news_ratings`, `news_topic_weights`. Миграции не предназначены для обновления чужой схемы.
- В Compose `api` и `migrator` монтируют `app/` только для чтения. `upgrade head` читает
  готовые ревизии и меняет БД; новые файлы ревизий создаются из WSL, не в этих контейнерах.
- Одноразовый сервис `news_seed` (образ `postgres:16`) после мигратора загружает дамп
  [`backend/news_snapshot.sql`](../../backend/news_snapshot.sql) только если таблица
  `news_articles` пуста; API ждёт его успешного завершения вместе с мигратором. Дамп содержит
  данные только таблиц `news_articles`, `news_article_feeds` и `news_feed_statuses` (без
  профилей, отметок и весов) и привязан к текущей схеме: после изменения колонок его нужно
  перегенерировать `pg_dump --data-only --inserts --column-inserts` по этим трём таблицам.
- Compose использует отдельный именованный том. Запуск приложения через Compose включает
  migrator; `docker compose down` без `-v` сохраняет том.

Порядок [создания и проверки revision](../../.agents/skills/database-migration/SKILL.md) использует
штатный Alembic для генерации и тестовый раннер для проверки применения на временной БД.

Чтобы сгенерировать revision без доступа к рабочей БД и `.env`, из `backend/` можно выполнить:

```bash
uv run --no-sync python -m scripts.create_revision -m "describe schema changes"
```

Нужны изменённые модели, один существующий Alembic head и локальный Docker через Unix-сокет.
[`create_revision.py`](../../backend/scripts/create_revision.py) использует тот же жизненный цикл
PostgreSQL, что и `scripts.run_tests`: поднимает только `postgres_test` и убирает свой Compose-проект.
Для генерации пароли временные, порт выбирает Docker, конфигурация из `.env` или `.env.test` не читается.
Команда применяет к своей БД только существующие ревизии и выводит путь к новому файлу, не применяя его.
Если схема не изменилась, команда сообщает об этом и завершает работу без создания файла.
[Правила запуска инфраструктуры и миграций](../../AGENTS.md#безопасность-и-данные) действуют и для этой команды.

### Отдельная тестовая PostgreSQL

- Интеграционный набор проверяет запрос через AsyncSession на отдельной PostgreSQL 16.
  До и после набора сверяются имя БД и роль, таблицы `public`, Alembic heads и отсутствие строк
  в прикладных таблицах. Тест хранения профилей фиксирует две записи, читает их из другой
  сессии и удаляет только записи с созданными в тесте UUID, в том числе при провале assertions.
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
loopback-порт (5032 по образцу). Он создаёт Compose-проект с уникальным именем и PostgreSQL
на `tmpfs`, применяет миграции к тестовой БД, дважды запускает integration в отдельных
процессах и убирает свой Compose-проект. Тестовые пароли не должны совпадать с рабочими.

Браузерный E2E использует тот же `compose.test.yml` и `scripts.migrate_test_db`, но запускает
свой экземпляр PostgreSQL без публикации порта и не запускает pytest.
[Запуск и жизненный цикл E2E](../../frontend/AGENTS.md#браузерные-тесты).

## Профиль пользователя: план реализации

Для профиля из [тестового задания](../requirements.md#что-нужно-сделать) реализованы расчёт
по дате рождения, хранение и гостевой API. [Кабинет DaySpace](../../frontend/src/pages/dashboard/DashboardPage.tsx)
открывает одну гостевую сессию для привычек и [плитки профиля](../../frontend/src/features/profile/ProfileTile.tsx).
Плитка загружает профиль и позволяет создать или изменить его; возраст и знак зодиака берутся из ответа API.

1. **Логика даты рождения — реализована.** [`calculate_birth_details`](../../backend/app/api/profile/service.py)
   отклоняет дату рождения позже переданной даты расчёта, возвращает возраст в полных годах
   и знак зодиака. Для родившихся 29 февраля возраст увеличивается 1 марта в невисокосный год.
   [Unit-тесты](../../backend/tests/unit/test_profile_birth_details.py) проверяют ошибку,
   дни рождения и переходы между знаками без API и БД.
2. **Хранение — реализовано.** [Модель `Profile`](../../backend/app/db/models/profile.py) и
   [первая ревизия Alembic](../../backend/app/alembic/versions/44251fd718e3_add_profile_table.py)
   задают таблицу `profiles`: UUID — первичный ключ, `birth_date` (`DATE`) и `interests`
   (`TEXT[]`) обязательны, пустой список допустим. Возраст и знак не сохраняются.
   [Тесты хранения](../../backend/tests/integration/test_profile_storage.py) проверяют, что два
   профиля с одной датой рождения сохраняются под разными UUID. Повторный UUID и `NULL` в любом
   из обязательных полей отклоняются PostgreSQL без частичной записи в транзакции.
3. **API — реализован.** `POST /api/guest-session` отвечает `204` и выдаёт cookie только при
   отсутствии действующей сессии. Профиль при этом не создаётся. Cookie содержит UUID и срок,
   защищённые HMAC-SHA256, действует 30 дней и не продлевается при повторном вызове. После очистки
   cookie, истечения срока или смены ключа восстановить доступ к прежнему профилю нельзя.
   - `GET /api/profile` возвращает `birth_date`, `interests`, `age` и `zodiac_sign` или `404`, если
     профиль не сохранён. Возраст считается на текущую дату UTC.
   - `PUT /api/profile` принимает `birth_date` и `interests`, создаёт профиль (`201`) или полностью
     обновляет (`200`). Будущая дата, неизвестные или повторяющиеся темы и лишние поля дают `422`.
     Допустимые темы заданы в [`NewsTopic`](../../backend/app/news_topics.py):
     `space_and_astronomy`, `engineering_and_technology`, `earth_and_environment`,
     `physics_and_chemistry`, `biology_and_evolution`, `energy`,
     `health_medicine_and_nutrition`, `psychology_and_behavior`, `history_and_archaeology`,
     `education`, `business_and_industry`, `ai_and_computing`.
     В JSON и PostgreSQL коды остаются строками; `ProfileRead` возвращает их как `NewsTopic`.
     Пустой список допустим.
    - `DELETE /api/guest-session/data` в одной транзакции удаляет привычки гостя и его профиль
      (оценки и веса новостей уходят каскадом с профилем); гостевая cookie сохраняется, ответ `204`
      без тела, повторный сброс тоже `204`.
   - Обе операции профиля возвращают `401` без действующей cookie. Если браузер прислал `Origin`,
     `POST` и `PUT` отвергают запрос с другого origin (`403`).
    - Middleware добавляет `Cache-Control: no-store` к ответам `/api/guest-session`,
      `/api/profile` и маршрутам привычек, включая ошибки запроса (`4xx`). `/openapi.json` не затронут.
4. **Проверка.** [HTTP-тесты](../../backend/tests/integration/test_profile_api.py) проверяют
   `Set-Cookie`, изоляцию двух гостей, сохранение всех тем интересов и чтение из API и БД,
   повторный и конкурентный `PUT`, отказ для подменённой или просроченной cookie и чужого `Origin`.
   Для каждого невалидного `PUT` проверяются поле и причина `422`, а данные сверяются из отдельной
   сессии БД. Возраст проверяется на фиксированную дату. Полный прогон и аудит очистки — по разделу
   [тестовой PostgreSQL](#отдельная-тестовая-postgresql).

## Календарь и привычки

Календарь передаёт выбранный день в `YYYY-MM-DD`. Сервер хранит отметку как `DATE`, не
подставляет «сегодня» и не пересчитывает день по часовому поясу. Допустима любая корректная
календарная дата, в том числе будущая. Отдельного ресурса календаря нет.
На [странице кабинета](../../frontend/src/pages/dashboard/DashboardPage.tsx) календарь и плитка привычек
используют один выбранный день. [Клиент привычек](../../frontend/src/shared/api/habits.ts) работает
через тот же origin и не зависит от наличия профиля.

| Операция | Контракт |
|---|---|
| `POST /api/habits` | Принимает `{"name": "Читать"}`, возвращает `201` и `{id, name}`. После обрезки пробелов нужно 1–100 символов; одинаковые имена допустимы. Повторный `POST` создаёт новую привычку. |
| `PATCH /api/habits/{habit_id}` | Переименовывает привычку. Принимает `{"name": "Читать книги"}`, возвращает `200` и `{id, name}`. Валидация имени та же, что при создании (после обрезки пробелов нужно 1–100 символов, одинаковые допустимы); отметки привычки сохраняются. Чужая и несуществующая привычка — одинаковый `404`. |
| `GET /api/habits?date=YYYY-MM-DD` | Возвращает `200` и `{date, items, next_offset}`. В `items` у каждой привычки есть `id`, `name`, `completed` на выбранную дату и `completed_dates` — выполненные дни за окно `[выбранный день − 6, выбранный день]` по возрастанию (пустой список, если отметок в окне нет). `limit` — от 1 до 100 (по умолчанию 50), `offset` — с 0. `next_offset: null` означает конец списка. Порядок: по времени создания, затем по UUID. |
| `PUT /api/habits/{habit_id}/completions/{date}` | Создаёт отметку за день, если её не было. Повтор не меняет результат. Ответ `204`, тела запроса и ответа нет. |
| `DELETE /api/habits/{habit_id}/completions/{date}` | Снимает отметку. У своей существующей привычки отсутствие отметки не считается ошибкой. Ответ `204` без тела. |
| `GET /api/habits/{habit_id}/completions?from_date=…&to_date=…` | Возвращает `200` и `{completed_dates: [...]}` по возрастанию. Обе границы входят в период, максимум 31 день. Если отметок нет — `[]` в `completed_dates`. |
| `DELETE /api/habits/{habit_id}` | Удаляет привычку вместе со всеми её отметками. Ответ `204` без тела. Повторное удаление, чужая и несуществующая привычка — одинаковый `404`. |

Обязательна действующая гостевая cookie (`401` без неё); заполненный профиль не нужен.
UUID владельца берётся из сессии, клиент его не передаёт. Запись с чужого `Origin` даёт `403`,
чужая и несуществующая привычка — одинаковый `404`, неверные входные данные — `422`.

[Модели](../../backend/app/db/models/habit.py) и
[ревизия `b8b5de0ace7f`](../../backend/app/alembic/versions/b8b5de0ace7f_add_habits_and_daily_completions.py)
добавляют `habits` с индексом `(guest_id, created_at, id)` и `habit_completions` с первичным
ключом `(habit_id, day)`. Внешний ключ на привычку удаляет её отметки при удалении строки привычки;
связи с `profiles` нет. Откат ревизии удаляет обе новые таблицы и их данные.

[Интеграционные тесты](../../backend/tests/integration/test_habits_api.py) проверяют хранение
без профиля, изоляцию гостей, чтение истории и повторные запросы на временной PostgreSQL.

## Новости из RSS

`GET /api/news` читает PostgreSQL; гостевая cookie необязательна. В JSON есть `items`, `feeds`
и `adaptation`. У новости — `id` (UUID), `title`, `url`, `source`, `published_at` (UTC, ISO 8601),
`rss_categories` (RSS-рубрики `science`, `health`, `technology`, `environment`, `society`), `topics`
(`NewsTopic[] | null`: `null` — заголовок ещё не размечен, `[]` — подходящих тем нет), `rating`
(`interesting`, `not_interesting` или `null`) и `reasons`. `rss_categories` собираются из всех
связей статьи с лентами в порядке реестра без повторов. Статьи без связей `news_article_feeds`
в выдачу не попадают. API ранжирует один и тот же пул: до 20 свежих уникальных статей из каждой
ленты, затем общий список без дублей — сейчас до 120 записей.

Для сохранённого профиля балл равен `2 × число уникальных совпадений с интересами + сумма весов
уникальных тем статьи`. Нейтральная тема даёт 0. Статьи идут по убыванию балла, затем по убыванию
даты публикации и по возрастанию URL. Статьи с `topics: null` или `[]` также участвуют, с нулевым
баллом. `reasons` перечисляет непустые группы `{kind, topics, score}` в порядке
`profile_interest`, `positive_rating`, `negative_rating`. В группе — только темы с фактическим
вкладом, в порядке `NewsTopic`; `score` — сумма вкладов группы со знаком.

`adaptation.weights` содержит веса профиля как список
`{topic, weight, positive_count, negative_count}` в порядке `NewsTopic`: сохранённый
итоговый вес (ненулевой) и сырые количества отметок каждого знака по теме без обрезки.
Тема со встречными отметками попадает в список и при итоговом весе `0`.
`adaptation.ratings_count` считает все отметки профиля, включая статьи вне пула.
Без действующей cookie или сохранённого профиля выдача идёт по дате и URL; у всех статей
`rating: null` и `reasons: []`, а `adaptation` равно `{"weights": [], "ratings_count": 0}`.

`feeds` — список объектов `{id, source, rss_category, status}` в порядке реестра. `id` отличает
ленты даже в одной рубрике; `status` берётся из `news_feed_statuses` и принимает `ok` или
`unavailable`; отсутствие строки статуса означает `unavailable`. Статус информационный:
сохранённые статьи ленты со статусом `unavailable` остаются в выдаче. При доступной БД ответ
всегда `200`, в том числе с пустым `items` и при недоступности всех лент; `503` при сбое лент
не возвращается. Успешный ответ помечен `Cache-Control: no-store`. Запрос не обращается к RSS
и не сохраняет статьи; RSS опрашивает только ручной сборщик.

`PUT /api/news/{article_id}/rating` сохраняет отметку профиля. Тело `{value}` принимает
`interesting` или `not_interesting`; лишние поля и другие значения дают `422`. Нужны гостевые
cookie (`401`) и совпадающий `Origin` (`403`). Если профиль или статья не найдены — `404`;
если у статьи `news_topics` `null` или `[]` — `409`, отметка не сохраняется. Успех — `204` без тела.
В одной транзакции строка `news_ratings` создаётся или обновляется, затем `news_topic_weights`
профиля пересчитываются из всех его отметок: каждая уникальная тема статьи даёт `+1` за
`interesting` и `-1` за `not_interesting`, сумма ограничивается диапазоном `[-2, 2]`, нулевые веса
не хранятся. Ответы помечены `Cache-Control: no-store`.

`DELETE /api/news/{article_id}/rating` снимает отметку профиля. Нужны те же гостевая сессия
(`401`) и совпадающий `Origin` (`403`); отсутствие профиля или статьи — `404`, а отсутствие самой
отметки не ошибка. Успех — `204` без тела. В одной транзакции отметка удаляется, после чего
`news_topic_weights` пересчитываются из оставшихся отметок профиля по тем же правилам. Ответы
помечены `Cache-Control: no-store`.

`DELETE /api/news/adaptation` без тела удаляет все отметки и веса текущего профиля в одной
транзакции. Блокировка строки профиля сериализует сброс с записью и снятием отметок.
Интересы сохраняются. Нужна гостевая сессия (`401`); чужой `Origin` даёт `403`, отсутствие
профиля — `404`. Успех, в том числе повторный сброс, — `204` без тела. Ответы помечены
`Cache-Control: no-store`.

`DELETE /api/news/management/articles` без тела удаляет в одной транзакции все статьи, их
связи с лентами, статусы лент, а также отметки и веса всех профилей; профили и привычки
сохраняются. Нужны гостевая сессия (`401`) и совпадающий `Origin` (`403`); сохранённый
профиль не требуется. Успех, в том числе при уже пустой базе, — `204` без тела. После
удаления таблица `news_articles` пуста, поэтому `news_seed` при следующем запуске Compose
загрузит дамп заново. Ответы помечены `Cache-Control: no-store`.

`POST /api/news/management/load-snapshot` без тела накатывает дамп `news_snapshot.sql` на
пустую базу. Путь к файлу задаёт константа `NEWS_SNAPSHOT_PATH` в сервисе новостей; в Compose
тот же файл смонтирован в API только для чтения. Нужны гостевая сессия (`401`) и совпадающий
`Origin` (`403`); сохранённый профиль не требуется. Если в `news_articles` уже есть статьи —
`409`, если файл недоступен — `503`. В одной транзакции исполняются только INSERT-операторы
дампа в таблицы `news_articles`, `news_article_feeds` и `news_feed_statuses`; остальные
строки pg_dump пропускаются. Успех — `200` со счётчиками вставленных строк
(`articles_inserted`, `feed_links_inserted`, `feed_statuses_inserted`). Ответы помечены
`Cache-Control: no-store`.

`POST /api/news/management/collect` без тела собирает новости только из RSS на пустую базу
без разметки тем. Нужны гостевая сессия (`401`) и совпадающий `Origin` (`403`); сохранённый
профиль не требуется. Если в `news_articles` уже есть статьи — `409` без сетевых вызовов;
если не прочиталась ни одна лента — `502`. В остальном действуют правила ручного сбора:
параллельный опрос ScienceDaily, постраничный NASA, дедупликация по URL, статьи сохраняются
с `news_topics = NULL`, обновляются связи с лентами и их статусы. Успех — `200` с полями
`feeds_read`, `articles_added` и `unavailable_feeds`. Ответы помечены
`Cache-Control: no-store`.

`POST /api/news/management/assign-topics` без тела запускает фоновую разметку через
Workers AI ровно одной пачки из не более чем 20 самых новых по дате публикации статей
с `news_topics IS NULL` (при равных датах — сначала сохранённые позже) и сразу отвечает `202`.
CLI-проход воркера размечает все ожидающие статьи пачками от старых к новым по времени
сохранения. Нужны гостевая сессия (`401`) и совпадающий `Origin` (`403`);
сохранённый профиль не требуется. Если пара
`CLOUDFLARE_ACCOUNT_ID`/`CLOUDFLARE_API_TOKEN` не настроена — `503` без создания задачи и
клиента. Если ожидающих статей нет, POST сразу возвращает `succeeded` с нулевыми счётчиками
без создания задачи и клиента. Состояние задачи хранится только в памяти процесса: повторный
POST во время работы не запускает вторую пачку, а возвращает текущее состояние. Итог читается
`GET /api/news/management/assign-topics/status` (нужна гостевая сессия, `401`): `state`
(`idle|running|succeeded|failed`), `batches_processed`, `articles_updated`,
`pending_remaining` и `error`. При сбое Workers AI задача переходит в `failed` с публичным
текстом ошибки, статьи остаются неразмеченными. Успешный пустой список тем сохраняется как
готовая разметка и повторно не отправляется. Ответы помечены `Cache-Control: no-store`.

| ID ленты | Источник и RSS | Рубрика | Допустимые ссылки |
|---|---|---|---|
| `sciencedaily-science` | Science Daily: [Science] | `science` | `www.sciencedaily.com/releases/…` |
| `sciencedaily-health` | Science Daily: [Health] | `health` | `www.sciencedaily.com/releases/…` |
| `sciencedaily-technology` | Science Daily: [SD Technology] | `technology` | `www.sciencedaily.com/releases/…` |
| `sciencedaily-environment` | Science Daily: [Environment] | `environment` | `www.sciencedaily.com/releases/…` |
| `sciencedaily-society` | Science Daily: [Society] | `society` | `www.sciencedaily.com/releases/…` |
| `nasa-technology` | NASA: [Technology] | `technology` | `www.nasa.gov`, `science.nasa.gov` |

Загрузчик ручного сбора запрашивает фиксированные HTTPS-ленты параллельно (до трёх соединений),
без редиректов, ключей или передачи гостевой cookie. На ленту — до 5 секунд и 512 КиБ тела ответа.
XML с DTD отклоняется, неполные записи пропускаются. Причина недоступности остаётся в серверном
логе: для ошибок обработки пишется фиксированное сообщение, для ошибок внешнего HTTP и
тайм-аутов — тип исключения; в `feeds` API попадает только статус ленты.

[Модель `NewsArticle`](../../backend/app/db/models/news_article.py) описывает таблицу ручного
сбора: `id` — UUID, `url` — уникальная ссылка, `rss_guid` — необязательный идентификатор записи
RSS без ограничения уникальности. `source` и `title` обязательны. По `published_at` есть индекс;
`created_at` по умолчанию задаёт PostgreSQL. Оба поля времени — `TIMESTAMPTZ`.
В `news_topics` (`TEXT[]`) `NULL` означает, что статья ещё не размечена, а `[]` — что подходящих
тем не найдено; API отдаёт это поле как `topics`. Воркер заполняет его при ручном запуске.

[Модели `NewsArticleFeed` и `NewsFeedStatus`](../../backend/app/db/models/news_article.py)
описывают таблицы лент. `news_article_feeds` хранит связь статьи с лентой: `article_id` —
UUID с FK на `news_articles.id` и `ON DELETE CASCADE`, `feed_id` — строковый ID из `FEEDS`;
первичный ключ составной по обоим полям, по `feed_id` есть индекс. `news_feed_statuses` хранит
последний результат опроса ленты: `feed_id` — первичный ключ, `status` (`TEXT`) ограничен CHECK
значениями `ok` и `unavailable`, `checked_at` — обязательный `TIMESTAMPTZ`. Сборщик заполняет
обе таблицы одной транзакцией после опроса RSS; API читает связи и статусы при выдаче.

[Модели `NewsRating` и `NewsTopicWeight`](../../backend/app/db/models/news_article.py)
описывают таблицы отметок и адаптации новостей. API читает их для персонализированной выдачи
и изменяет при сохранении или снятии отметок и при сбросе адаптации.
`news_ratings` хранит одну отметку профиля на статью: `profile_id` — UUID с FK на
`profiles.id` и `ON DELETE CASCADE`, `article_id` — UUID с FK на `news_articles.id` и
`ON DELETE CASCADE`, `value` (`TEXT`) ограничен CHECK значениями `interesting` и
`not_interesting`, `updated_at` — обязательный `TIMESTAMPTZ` с `server_default=now()`.
Первичный ключ — `(profile_id, article_id)`. `news_topic_weights` хранит ненулевые веса тем:
`profile_id` — UUID с FK на `profiles.id` и `ON DELETE CASCADE`, `topic` (`TEXT`) — код темы
`NewsTopic`, проверяемый приложением, `weight` (`INTEGER`) ограничен CHECK диапазоном от -2 до 2;
первичный ключ — `(profile_id, topic)`. Отметки и веса удаляются каскадом вместе с профилем.

Чтобы добавить RSS 2.0, проверьте условия показа заголовков, добавьте запись в
[`FEEDS`](../../backend/app/api/news/feeds.py) с уникальным `id`, источником, HTTPS-адресом,
рубрикой и разрешёнными доменами/путём статей. Обновите ожидания в
[тестах API](../../backend/tests/integration/test_news_api.py) на PostgreSQL и
[тестах загрузчика](../../backend/tests/unit/test_news.py). [Загрузчик и парсер](../../backend/app/api/news/rss.py)
используются ручным сбором; API читает сохранённые статьи и статусы из БД.

### Ручной сбор RSS

Из `backend/`, с установленными зависимостями и доступной мигрированной PostgreSQL, запустите:

```bash
uv run --no-sync python -m app.news_worker --collect-only
```

Команда использует настройки БД из окружения и `backend/.env`, не требует Cloudflare и сама
не применяет миграции. Если БД запущена через Compose с `POSTGRES_HOST=postgres_db`, запускайте
из `backend/` внутри уже запущенного сервиса: `docker compose exec api python -m app.news_worker --collect-only`.

- У ScienceDaily берутся все валидные записи из каждого из пяти выпусков Top (обычно до 60
  на ленту), без пагинации и без лимитов выдачи API.
- NASA: основной RSS, затем `paged=2` … `paged=6` только пока на текущей странице есть валидные
  записи и ни один URL не известен БД. Смешанная страница даёт свои новые статьи и завершает
  обход. Пустая страница тоже завершает его; за проход добавляется не больше 60 статей NASA.
  Если страница не загрузилась или XML не разобрался, накопленная пачка NASA и её связи
  не сохраняются: следующий проход начинает с первой страницы. Это не полный обход архива.
- [Сборщик](../../backend/app/api/news/ingestion.py) после всех HTTP-запросов одной короткой
  транзакцией сохраняет новые статьи, связи `news_article_feeds` и статусы всех шести лент
  в `news_feed_statuses` (`ok`/`unavailable` и `checked_at`). Связь сохраняется для каждой
  успешно прочитанной записи, включая уже существовавшие статьи; их `title`, `url`,
  `published_at`, `source`, `rss_guid` и `news_topics` не перезаписываются. При повторах среди
  новых записей выбирается более свежая; GUID на дедупликацию не влияет.
- Статус ScienceDaily определяется результатом её ленты. NASA получает `ok` только при полном
  обходе страниц без ошибок; сбой любой страницы помечает ленту `unavailable`.
- Итог содержит число прочитанных лент и новых строк, а также ID недоступных лент. При частичном
  отказе статьи и связи из остальных лент сохраняются. Код `1` означает, что не удалось прочитать
  ни одной ленты либо произошла ошибка настроек или БД; код `0` допускает отсутствие новых статей.

### Ручная разметка тем

Для разметки неразмеченных статей через Cloudflare Workers AI выполните из `backend/`:

```bash
uv run --no-sync python -m app.news_worker --collect-and-process
```

В Compose внутри уже запущенного сервиса: `docker compose exec api python -m app.news_worker --collect-and-process`.
Режим `--collect-and-process` сначала собирает RSS, затем размечает статьи с `news_topics IS NULL`
пачками не более 20 штук и завершается. Чтобы разметить только уже сохранённые статьи без сбора RSS,
используйте `--process-only`:

```bash
uv run --no-sync python -m app.news_worker --process-only
```

В Compose: `docker compose exec api python -m app.news_worker --process-only`.
Без `--max-batches` в обоих режимах размечаются все ожидающие статьи; параметр
`--max-batches N` ограничивает число пачек (например `--max-batches 1` — до 20 статей).
Для них нужны обе настройки Cloudflare, `--collect-only` и API от них не зависят. Успешный
`[]` сохраняется и повторно не отправляется; при ошибке Cloudflare оставшиеся статьи сохраняют
`NULL`, а уже размеченные строки не перезаписываются. Ошибка настроек, БД, сети или Cloudflare
или недоступность всех RSS-лент в `--collect-and-process` дают код `1`; успешный `--process-only`
возвращает `0`, в том числе когда неразмеченных статей нет. Запрос к Workers AI ограничен
60 секундами; при тайм-ауте или сетевой ошибке пачка автоматически повторяется один раз через
2 секунды. Время ответа и безопасная причина ошибки пишутся в лог в секундах без токена и заголовков.

[Science]: https://www.sciencedaily.com/rss/top/science.xml
[Health]: https://www.sciencedaily.com/rss/top/health.xml
[SD Technology]: https://www.sciencedaily.com/rss/top/technology.xml
[Environment]: https://www.sciencedaily.com/rss/top/environment.xml
[Society]: https://www.sciencedaily.com/rss/top/society.xml
[Technology]: https://www.nasa.gov/technology/feed/

## Сигналы обновления (BreakageSignals)

- Изменились маршруты, env-контракт, lifecycle приложения, схема или Compose.
- Изменились конфигурация логирования, формат или место вывода логов.
- Добавились ORM-модели, ревизии либо тесты с записью данных.
- Изменился расчёт возраста и знака, хранение или API профиля либо привычек.
- Изменились источники RSS, обработка их сбоев или контракт новостей.
- Изменились локальные инструкции backend, маршрутизация стандартов или команды проверок.
