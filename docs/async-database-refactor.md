# Асинхронный слой PostgreSQL

Первый архитектурный этап выполняется отдельной веткой поверх production
baseline. Он не меняет схему данных и бизнес-функции бота.

## Изменение потока выполнения

```mermaid
flowchart LR
    H["Aiogram handler"] -->|"await"| C["Async controller"]
    C -->|"await"| R["Async repository"]
    R -->|"acquire"| P["asyncpg.Pool"]
    P --> PG["PostgreSQL 15"]
```

Вместо одного общего `psycopg2 connection` приложение создаёт `asyncpg.Pool`.
Каждая операция получает соединение из пула на ограниченное время, а shutdown
бота ожидает корректного закрытия пула с таймаутом.

## Принятые решения

- Все методы repository interfaces стали coroutine-функциями.
- Контроллеры, middleware и обработчики явно используют `await`.
- Создание пользователя вместе с записью подписок выполняется в транзакции.
- Активация invite-кода защищена `SELECT ... FOR UPDATE` и одной транзакцией.
- Обновление пользователя и профиля использует PostgreSQL upsert.
- Динамические имена колонок подписок допускаются только из фиксированного
  allowlist, потому что SQL-параметры нельзя использовать как идентификаторы.
- Синхронный `psycopg2` пока остаётся только в однократном migration runner и не
  выполняется внутри event loop бота.

## Настройки пула

| Переменная | Значение по умолчанию |
|---|---:|
| `POSTGRES_POOL_MIN_SIZE` | `1` |
| `POSTGRES_POOL_MAX_SIZE` | `10` |
| `POSTGRES_COMMAND_TIMEOUT` | `30` секунд |

## Проверки

Unit-тесты проверяют async middleware и контроллеры. Отдельный integration suite
поднимает PostgreSQL 15, применяет реальные миграции и проверяет пользователей,
профили, права, invite-коды, коворкинг и клубные подписки. Integration suite
запускается только при `ITAM_TEST_DATABASE=1`, чтобы исключить случайное
подключение к production.

## Следующий выполненный этап

In-memory APScheduler заменён PostgreSQL job queue с транзакционным worker,
а FSM перенесён в Redis. Текущая схема описана в
[reliability-refactor.md](reliability-refactor.md).
