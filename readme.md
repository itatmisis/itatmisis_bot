# ITAM Community Platform

Единый продукт ITAM: Telegram-бот, Mini App, административная панель и durable
worker. Платформа показывает афишу, напоминает о планах, принимает заявки на
лимитированные события, подтверждает посещение динамическим QR, начисляет баллы,
ведёт курсы и базу знаний.

Архитектура описана в
[community-platform-architecture](docs/community-platform-architecture.md),
безопасность — в
[community-platform-security-privacy](docs/community-platform-security-privacy.md),
запуск — в [community-platform-operations](docs/community-platform-operations.md).
Полный продуктовый backlog находится в
[community-platform-backlog](docs/community-platform-backlog.md), а результат
первой production-выкладки — в
[community-platform-deployment-2026-08-07](docs/community-platform-deployment-2026-08-07.md).

## Возможности

- открытые события без обязательной регистрации и отдельные limited events;
- индивидуальные/командные заявки, capacity и waitlist;
- регулярные курсы, подписки, переносы и отмены;
- динамический self-check QR и ручная отметка из базы бота;
- append-only points ledger, бонусы, reversal и opt-in рейтинги;
- база знаний клубов, курсов, возможностей и переходы на `info.itatmisis.ru`;
- единая адаптивная админка событий, чекина, заявок, контента, аналитики и
  рассылок;
- scoped RBAC, admin audit, rate limiting и HMAC Telegram auth;
- существующий коворкинг, i18n и fallback-интерфейс бота.

## Стек

- Python 3.12, aiogram, FastAPI, asyncpg;
- React 19, TypeScript, Vite;
- PostgreSQL 15, Redis 7;
- PostgreSQL job/outbox queue, Docker Compose, Nginx.

## Структура проекта

```
├── src/
│   ├── bot/           # Основной функционал бота
│   ├── community/     # доменные модели и application services
│   ├── controllers/   # Контроллеры бизнес-логики
│   ├── repositories/  # репозитории базы данных
│   ├── web/           # FastAPI и API routes
│   └── utils/         # Всспомогательные функции
├── frontend/          # Telegram Mini App + admin UI
├── translations/     # файлы локализации
├── docker/           # конфигурация Docker
├── postgres/         # скрипты базы данных
└── requirements/     # зависимости
```

## Развертывание у себя

1. Создайте виртуальное окружение:
   ```bash
   python3.12 -m venv .venv
   source .venv/bin/activate
   ```

2. Установите зависимости:
   ```bash
   pip install -r requirements/dev.txt
   ```

3. Скопируйте `.env.template` в `.env`, заполните секреты и
   `COMMUNITY_OWNER_IDS`.
4. Установите frontend-зависимости: `cd frontend && npm ci`.
5. Запустите `make dev-db`, `make migrate`, `make dev-build`.
6. Проверьте `make test` и `make frontend-build`.

Для demo data выполните `make seed-demo`; скрипт отказывается работать при
`APP_ENVIRONMENT=production`.

## Развертывание в Docker

Для запуска всего продукта через Docker:

```bash
make dev-db
make dev-build
make dev-logs #для просмотра логов
```

Compose дождётся PostgreSQL/Redis, применит миграции, затем запустит bot, API и
frontend. Отдельный запуск и проверка:

```bash
make migrate
make migrate-check
```
🎉
## Лицензия

[License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)

## 💬 Связь

Если обнаружили ошибку или есть вопросы — пишите в телеграме @derebasik

### Прошедшие мероприятия и конверсии

В админке «Мероприятия» по умолчанию видны текущие/будущие встречи и черновики без
даты. Выберите «Период → Все даты» или «Прошедшие» для истории. Во вкладке «Архив»
по умолчанию видны все даты. Формат и полнота ответа API не изменены.

Для мягкой архивации используйте отдельную команду с переменными подключения
`POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB` и учётными данными приложения
`POSTGRES_RUNTIME_USER` / `POSTGRES_RUNTIME_PASSWORD` (в dev: `POSTGRES_USER` /
`POSTGRES_PASSWORD`). Проверка только читает БД и показывает ID одной пачки:

```bash
python scripts/archive_past_events.py --community-id 1 --limit 50
# После проверки, для той же базы и сообщества:
python scripts/archive_past_events.py --community-id 1 --limit 50 --apply
```

Команда архивирует только опубликованные события, у которых последняя неотменённая
встреча закончилась не менее семи дней назад. События без действительных дат,
незавершённые и черновики остаются как есть. Регистрация закрывается; заявки,
посещения и баллы сохраняются. ID и прежний флаг регистрации записываются в журнал
`event.auto_archived`. Заблокированные мероприятия пропускаются; при одновременном
редактировании дат вся незавершённая пачка откатывается. Повтор безопасен.
Команду с `--apply` можно запускать ежедневно своим планировщиком; установка
патча сама по себе **не запускает** массовых изменений. Чтобы вернуть событие,
восстановите черновик из архива, проверьте даты и регистрацию и опубликуйте его снова.

В сводке конверсия из заявок считается по уникальным подавшим неотозванную заявку;
из подтверждений — по уникальным владельцам одобренной заявки (`approved`).
Посещение засчитывается только при неотозванной отметке на **том же** мероприятии.
Спонтанная отметка на другом событии не засчитывается; ноль в знаменателе даёт `null`.
