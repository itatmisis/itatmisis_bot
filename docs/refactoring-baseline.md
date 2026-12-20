# ITAM bot: production baseline и план рефакторинга

Документ фиксирует исходную точку перед изменением архитектуры. Секреты и
значения production `.env` не копировались.

## Сверенные источники

| Источник | Состояние |
|---|---|
| GitHub `teslaistra/bot-dev` | ветка `dev`, commit `dd9e978947af39b004c8aa43e7e42fc188ef25d0` |
| Сервер | `/home/onixx/bot-dev`, read-only снимок от 7 августа 2026 года |
| Запущенный контейнер | код совпал со снимком сервера для всех 65 проверенных файлов |

Из 65 сопоставленных файлов 54 совпадали и 11 отличались. Изменения Python в
трёх файлах были только в docstring. Функциональные расхождения находились в
Docker/Compose, схеме SQL и переводах. В частности, production уже содержит
`telegram_users.timestamp`, которого не было в GitHub-версии.

## Текущая архитектура production

```mermaid
flowchart LR
    TG["Telegram API"] <-->|"long polling"| BOT["Aiogram bot"]
    BOT -->|"asyncpg pool"| PG["PostgreSQL 15"]
    BOT --> JOBS["PostgreSQL persistent jobs"]
    BOT --> REDIS["Redis FSM storage"]
```

Приложение собирает Dispatcher в `src/bot/main.py`, создаёт `asyncpg.Pool` и
передаёт зависимости через middleware. Многошаговые диалоги хранятся в Redis,
а отложенные задания — в PostgreSQL и атомарно забираются worker-процессом.

## Зафиксированные риски

1. Production-образ копировал весь build context, поэтому `.env` попадал в
   образ. Это устранено в локальном baseline с помощью `.dockerignore` и
   выборочного `COPY`.
2. DSN PostgreSQL с паролем печатался при запуске. Вывод удалён.
3. Синхронный DB-слой заменён на `asyncpg.Pool`.
4. Отложенные задания переживают restart/deploy.
5. Redis используется как устойчивое FSM-хранилище.
6. В исходном репозитории не было тестов, CI, healthcheck и истории миграций.

## Что входит в baseline-ветку

- точный обезличенный снимок production-кода;
- `.dockerignore`, минимальный runtime-образ и проверка отсутствия `.env`;
- удаление вывода PostgreSQL DSN;
- characterization-тесты и GitHub Actions для Python 3.11;
- последовательные SQL-миграции с таблицей `schema_migrations` и advisory lock;
- healthcheck PostgreSQL/Redis и migration-service перед запуском бота;
- привязка production-портов PostgreSQL и Redis только к loopback.

Baseline не обновляет зависимости и не меняет бизнес-логику. Это позволяет
отделить перенос фактического production-состояния от следующего рефакторинга.

## Целевая последовательность рефакторинга

1. Characterization, repository integration и dispatcher-level Telegram E2E
   тесты добавлены.
2. Async connection pool и асинхронные репозитории внедрены.
3. Transport Aiogram разделён с application services профиля, коворкинга,
   рассылок и аудита.
4. Расписание перенесено в PostgreSQL с конкурентно-безопасным worker.
5. Redis используется для FSM storage.
6. После стабилизации обновить зафиксированные зависимости отдельными PR с
   миграционными тестами.

## Безопасный выпуск baseline

Перед первым применением миграций необходим свежий `pg_dump`. Сначала следует
проверить Compose-конфигурацию и собрать образ, затем выполнить миграции на
копии production-базы. Только после проверки схемы и smoke-теста допустим
rolling restart бота. Текущая локальная работа не меняла сервер и базу данных.
