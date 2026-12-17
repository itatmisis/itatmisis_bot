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
