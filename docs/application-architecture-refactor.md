# Application architecture и надёжные рассылки

Документ описывает второй этап рефакторинга ITAM bot после внедрения Redis FSM
и PostgreSQL scheduler.

## Слои

```mermaid
flowchart LR
    TG["Telegram update"] --> R["Aiogram routers"]
    R --> S["Application services"]
    S --> REP["Async repositories"]
    REP --> PG["PostgreSQL"]
    R --> FSM["Redis FSM"]
    W["Concurrent scheduler"] --> S
    S --> API["Telegram Bot API"]
```

Transport handlers теперь отвечают только за разбор Telegram update,
локализованный текст и клавиатуры. Бизнес-сценарии выполняют:

- `ProfileService` — сохранение профиля, экспорт и admin invite;
- `CoworkingService` — смена статуса, таймеры, уведомления и аудит;
- `BroadcastService` — постановка, отмена и выполнение рассылок;
- `AdminAuditService` — append-only журнал привилегированных действий;
- `PersistentScheduler` — конкурентное выполнение постоянных заданий.

Большие transport-модули разделены на небольшие роутеры:

- `profile_user.py`, `profile_admin.py`, `profile_state.py`,
  `profile_views.py`;
- `coworking_user.py`, `coworking_admin.py`;
- `broadcast_flow.py`, `broadcast_state.py`, `broadcast_views.py`.

Файлы `profile.py`, `coworking.py` и `broadcast.py` остались только точками
сборки дочерних routers.

## Рассылки

Нажатие «Отправить» больше не выполняет массовую отправку внутри Telegram
handler. Handler атомарно создаёт `broadcasts` и задание `scheduled_jobs`, после
чего сразу отвечает пользователю.

При первом выполнении аудитория фиксируется в `broadcast_deliveries`. Пара
`(broadcast_id, user_id)` уникальна, поэтому повторный запуск пропускает уже
успешные доставки. После crash возможна повторная доставка только в узком окне
между успешным ответом Telegram и фиксацией `sent` в PostgreSQL — внешняя
Telegram API не предоставляет транзакционного exactly-once протокола.

Отправки выполняются конкурентно, но начало запросов ограничивается общим rate
limiter. Длинная рассылка занимает один scheduler slot и не блокирует изменение
статуса коворкинга или другую рассылку. Настройки:

- `SCHEDULER_CONCURRENCY`;
- `SCHEDULER_STALE_AFTER_SECONDS`;
- `BROADCAST_CONCURRENCY`;
- `BROADCAST_RATE_LIMIT`;
- `BROADCAST_DELIVERY_MAX_ATTEMPTS`.

Статусы рассылки: `queued`, `running`, `completed`,
`completed_with_errors`, `cancelled`, `failed`.

## Аудит

`admin_audit_log` хранит actor, действие, тип и идентификатор сущности,
JSON-details и время. Записываются:

- постановка, отмена, завершение и окончательная ошибка рассылки;
- открытие/закрытие коворкинга и перехват управления;
- экспорт профилей;
- создание и активация admin invite.

Invite-код и текст рассылки в audit details не копируются.

Примеры operational-проверок:

```sql
SELECT status, count(*)
FROM broadcasts
GROUP BY status;

SELECT id, action, actor_id, entity_id, created_at
FROM admin_audit_log
ORDER BY created_at DESC
LIMIT 50;

SELECT id, kind, attempts, last_error
FROM scheduled_jobs
WHERE status = 'failed';
```

## End-to-end тесты

`tests/test_e2e_bot_flows.py` подаёт сырые Telegram updates через
`Dispatcher.feed_raw_update`. Тесты проходят реальные callback filters, Router,
FSM и dependency injection для трёх сценариев:

1. редактирование и сохранение профиля;
2. подтверждение рассылки и неблокирующая постановка в очередь;
3. открытие коворкинга через единый use case.

Интеграционный тест PostgreSQL дополнительно проверяет, что двукратное
выполнение одной рассылки приводит к одной успешной доставке и двум audit
событиям: `queued` и `completed`.

## Миграция `0004`

`0004_audit_and_idempotent_broadcasts.sql` создаёт:

- `admin_audit_log`;
- `broadcasts`;
- `broadcast_deliveries`;
- индексы operational-выборок и захвата доставок.

Миграция расширяет схему и не удаляет существующие данные.
